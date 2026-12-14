import math
from enum import IntEnum

from .entity import GameObject
from .projectile import Bullet

# todo: fog of war


class TanksEnum(IntEnum):
    TANK = 0
    TWIN = 1
    FLANK = 2
    SNIPER = 3
    MACHINE_GUN = 4
    UNUSED1 = 5


# (angle_offset, reload, bullet_speed, bullet_damage, bullet_lifetime, bullet_radius, spread, count)
BARREL_LAYOUTS = {

    TanksEnum.TANK: [0]*8
}


class TankAgent(GameObject):
    def __init__(self, id: int, tank_type: TanksEnum = TanksEnum.TANK,
                 pos_x: float = 0.0, pos_y: float = 0.0, radius: float = 20.0,
                 health: float = 100.0, team: int = 1, color: str = "#00B2E1"):
        super().__init__(pos_x=pos_x, pos_y=pos_y, radius=radius, mass=radius, team=team)
        self.id = id
        self.tank_type = TanksEnum(tank_type)
        self.color = color
        self.max_health = health
        self.health = health

        self.experience = 0
        self.regen = 0.0

        # management
        self.fov: float = 500.0
        self.speed: float = 1.2
        self.move_x: float = 0.0
        self.move_y: float = 0.0
        self.shooting: bool = False
        self.mouse_relative: tuple[float, float] = (0.0, 0.0)
        self.last_fired_tick: int = -1
        self.reload_ticks: int = 12
        self.ticks: int = 0

        # upgradables
        self.upgrade_regen = 0
        self.upgrade_health = 0
        self.upgrade_bodydmg = 0
        self.upgrade_bspeed = 0
        self.upgrade_penetration = 0
        self.upgrade_damage = 0
        self.upgrade_reload = 0
        self.upgrade_mvspeed = 0

    def aim_relative(self):
        dx, dy = self.mouse_relative
        if dx == 0.0 and dy == 0.0:
            return
        self.angle = math.atan2(dy, dx)

    def get_visible_objects(self) -> list[GameObject]:
        return [
            e for e in self.tracker.query_rect(self.pos_x, self.pos_y, self.fov, self.fov)
            if e is not self
        ]

    def fire(self):
        if self.ticks - self.last_fired_tick < self.reload_ticks:
            return
        self.last_fired_tick = self.ticks
        bullet = Bullet(
            owner=self,
            angle=self.angle,
            speed=12.0 + self.upgrade_bspeed * 1.0,
            damage=10.0 + self.upgrade_damage * 2.0,
            lifetime=60,
            radius=6.0,
        )
        self.tracker.add_defered(bullet)
        self.apply_impulse(-math.cos(self.angle) * 0.5, -math.sin(self.angle) * 0.5)

    def tick(self):
        self.ticks += 1
        if self.regen:
            self.health = min(self.max_health, self.health + self.regen)

        mx, my = self.move_x, self.move_y
        mag = math.hypot(mx, my)
        if mag > 1.0:
            mx, my = mx / mag, my / mag
        spd = self.speed + self.upgrade_mvspeed * 0.15
        self.apply_impulse(mx * spd, my * spd)

        self.aim_relative()
        if self.shooting:
            self.fire()

        self.tick_position()
