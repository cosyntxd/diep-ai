import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import argparse
import ctypes
from time import perf_counter, sleep

import cv2
import torch

from agent.bot import AgentBatch, AgentInput
from agent.model import DiepModel
from simulator.engine import Engine
from simulator.render import Renderer, draw_frame


def get_wasd_input() -> tuple[float, float, bool]:
    user32 = ctypes.windll.user32
    mx = float(bool(user32.GetAsyncKeyState(ord("D")) & 0x8000)) - float(bool(user32.GetAsyncKeyState(ord("A")) & 0x8000))
    my = float(bool(user32.GetAsyncKeyState(ord("S")) & 0x8000)) - float(bool(user32.GetAsyncKeyState(ord("W")) & 0x8000))
    space = bool(user32.GetAsyncKeyState(0x20) & 0x8000)
    return mx, my, space


def main(args):
    device = "cuda" if torch.cuda.is_available() else "cpu"
    engine = Engine()
    agents = [engine.spawn_player(i) for i in range(max(1, args.bots))]

    model = DiepModel().to(device).eval()
    batch = AgentBatch(agents, model, device=device)

    renderer = Renderer(fps=30) if (not args.play and args.render > 0) else None

    mouse_state = {"x": agents[0].pos_x, "y": agents[0].pos_y, "down": False}
    play_size = 900

    if args.play:
        cv2.namedWindow("window", cv2.WINDOW_NORMAL)
        cv2.resizeWindow("window", play_size, play_size)

        def on_mouse(event, x, y, flags, param):
            mouse_state["x"] = x * (engine.width / play_size)
            mouse_state["y"] = y * (engine.height / play_size)
            if event == cv2.EVENT_LBUTTONDOWN:
                mouse_state["down"] = True
            elif event == cv2.EVENT_LBUTTONUP:
                mouse_state["down"] = False

        cv2.setMouseCallback("window", on_mouse)

    try:
        while True:
            t0 = perf_counter()
            overrides = None

            if args.play:
                mx, my, space = get_wasd_input()
                p0 = agents[0]
                overrides = {
                    0: AgentInput(
                        move_x=mx,
                        move_y=my,
                        mouse_relative=(mouse_state["x"] - p0.pos_x, mouse_state["y"] - p0.pos_y),
                        shooting=mouse_state["down"] or space,
                    )
                }

            with torch.inference_mode():
                batch.step(engine, overrides=overrides)

            engine.step()

            if not args.play:
                if renderer and engine.ticks % args.render == 0:
                    renderer.render(engine)
                print(engine.ticks)
            else:
                frame = draw_frame(engine, focus_agent=agents[0], size=play_size)
                cv2.imshow("window", frame)
                if (cv2.waitKey(1) & 0xFF) == 27 or cv2.getWindowProperty("window", cv2.WND_PROP_VISIBLE) < 1:
                    break
                sleep(max(0.0, 1.0 / 30.0 - (perf_counter() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        if args.play:
            cv2.destroyAllWindows()
        if renderer:
            renderer.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-r", "--render", type=int, default=1)
    parser.add_argument("--play", action="store_true")
    parser.add_argument("--bots", type=int, default=8)
    main(parser.parse_args())
