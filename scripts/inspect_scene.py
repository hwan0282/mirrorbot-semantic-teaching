"""Reproduce the installed URDF joint/link inspection in DIRECT mode."""

import argparse
from dataclasses import asdict
from importlib.metadata import version
import json
from pathlib import Path
import platform

from mirrorbot.sim.scene import PyBulletScene, CUBE_HALF_EXTENT, TABLE_TOP_Z


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with PyBulletScene() as world:
        report = {
            "python": platform.python_version(),
            "pybullet_python_distribution": version("pybullet"),
            "pybullet_api": world.p.getAPIVersion(),
            "tcp_link_index": world.tcp_link,
            "table_top_z_m": TABLE_TOP_Z,
            "cube_edge_m": CUBE_HALF_EXTENT * 2,
            "settled_cube_m": world.cube_position().as_list(),
            "joints": [asdict(joint) for joint in world.joints],
        }
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
