from dataclasses import dataclass
import math
import numpy as np
import torch

from agent.model import DiepModel, TOKEN_DIM, OBJ_DIM, OBJECT_TYPES_COUNT
from simulator.engine import Engine, GameMode
from simulator.entities.shapes import Shape
from simulator.entities.tanks import TankAgent
from simulator.entities.projectile import Bullet

SHAPE_TYPE_IDS = {
    "Square": 1,
    "Triangle": 2,
    "Pentagon": 3,
    "AlphaPentagon": 4,
    "CrasherS": 5,
    "CrasherL": 6,
}


def scale(x: float, ref: float = 1.0) -> float:
    return math.copysign(math.sqrt(abs(x) / ref), x) if x != 0.0 else 0.0


@dataclass(slots=True)
class AgentInput:
    move_x: float = 0.0
    move_y: float = 0.0
    mouse_relative: tuple[float, float] = (0.0, 0.0)
    shooting: bool = False


def get_object_type_id(e) -> int:
    if isinstance(e, Shape):
        tid = SHAPE_TYPE_IDS[e.shape_type]
    elif isinstance(e, TankAgent):
        tid = 10 + int(e.tank_type)
    elif isinstance(e, Bullet):
        tid = 20
    else:
        tid = 0
    assert 0 <= tid < OBJECT_TYPES_COUNT
    return tid


class AgentBatch:
    def __init__(self, agents: list[TankAgent], model: DiepModel, device: str | torch.device = "cpu"):
        assert len(agents) > 0
        self.agents = agents
        self.model = model
        self.device = torch.device(device)
        self.memory: torch.Tensor | None = None

    def encode(self, engine: Engine) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        B = len(self.agents)
        vis_lists = [a.get_visible_objects() for a in self.agents]
        max_n = max((len(v) for v in vis_lists), default=0)

        tok_np = np.zeros((B, TOKEN_DIM), dtype=np.float32)
        types_np = np.zeros((B, max_n), dtype=np.int64)
        feats_np = np.zeros((B, max_n, OBJ_DIM), dtype=np.float32)
        mask_np = np.ones((B, max_n), dtype=np.bool_)

        is_ffa = float(engine.gamemode == GameMode.FFA)
        is_4v4 = float(engine.gamemode == GameMode.TEAMS_4)

        for i, (agent, visible) in enumerate(zip(self.agents, vis_lists)):
            tok_np[i] = (
                scale(agent.experience, 1000.0),
                scale(agent.pos_x - engine.width / 2, engine.width / 2),
                scale(agent.pos_y - engine.height / 2, engine.height / 2),
                scale(agent.v_x, 10.0),
                scale(agent.v_y, 10.0),
                scale(agent.health, max(agent.max_health, 1.0)),
                scale(agent.upgrade_regen, 7.0),
                scale(agent.upgrade_health, 7.0),
                scale(agent.upgrade_bodydmg, 7.0),
                scale(agent.upgrade_bspeed, 7.0),
                scale(agent.upgrade_penetration, 7.0),
                scale(agent.upgrade_damage, 7.0),
                scale(agent.upgrade_reload, 7.0),
                scale(agent.upgrade_mvspeed, 7.0),
                scale(agent.ticks - agent.last_fired_tick, max(agent.reload_ticks, 1)),
                math.cos(agent.angle),
                math.sin(agent.angle),
                scale(agent.fov, engine.width),
                is_ffa,
                is_4v4,
            )

            for j, obj in enumerate(visible):
                types_np[i, j] = get_object_type_id(obj)
                mask_np[i, j] = False
                feats_np[i, j] = (
                    scale(obj.pos_x - agent.pos_x, agent.fov),
                    scale(obj.pos_y - agent.pos_y, agent.fov),
                    scale(obj.v_x, 10.0),
                    scale(obj.v_y, 10.0),
                    scale(obj.radius, 50.0),
                    math.cos(obj.angle),
                    math.sin(obj.angle),
                    float(not agent.can_hurt(obj)),
                    scale(obj.team, 4.0),
                )

        return (
            torch.from_numpy(tok_np).to(self.device),
            torch.from_numpy(types_np).to(self.device),
            torch.from_numpy(feats_np).to(self.device),
            torch.from_numpy(mask_np).to(self.device),
        )

    def decode(self, actions: torch.Tensor, overrides: dict[int, AgentInput] | None = None) -> torch.Tensor:
        B = len(self.agents)
        loss_mask = torch.ones(B, dtype=torch.bool, device=actions.device)
        act_np = actions.detach().cpu().numpy()

        for i, agent in enumerate(self.agents):
            if overrides and i in overrides:
                ov = overrides[i]
                agent.move_x = ov.move_x
                agent.move_y = ov.move_y
                agent.mouse_relative = ov.mouse_relative
                agent.shooting = ov.shooting
                loss_mask[i] = False
            else:
                a = act_np[i]
                agent.move_x = math.tanh(float(a[0]))
                agent.move_y = math.tanh(float(a[1]))
                agent.mouse_relative = (float(a[2]), float(a[3]))
                agent.shooting = float(a[4]) > 0.0

        return loss_mask

    def step(self, engine: Engine, overrides: dict[int, AgentInput] | None = None) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        ego_stats, obj_types, obj_features, pad_mask = self.encode(engine)
        actions, pointers, value, self.memory = self.model(
            ego_stats, obj_types, obj_features, pad_mask, self.memory
        )
        loss_mask = self.decode(actions, overrides=overrides)
        return actions, pointers, value, loss_mask