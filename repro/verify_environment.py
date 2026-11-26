"""Read-only verification of the pinned Windows dependency environment.

This verifies dependencies and basic native imports. It never opens a camera,
window or MediaPipe model. It is not the application's regression protocol.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import sys


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 11):
        raise ValueError("The lock targets Windows CPython 3.11")
    expected = json.loads(args.audit.read_text(encoding="utf-8"))
    prefix = Path(sys.prefix)
    actual_conda = []
    for path in (prefix / "conda-meta").glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        actual_conda.append({key: record[key] for key in ("name", "version", "build", "subdir", "url", "md5", "sha256")})
    if sorted(actual_conda, key=lambda item: item["name"]) != sorted(expected["conda_packages"], key=lambda item: item["name"]):
        raise ValueError("Conda package identities or archive hashes differ from the lock")
    actual = {}
    for distribution in metadata.distributions():
        name = normalized(distribution.metadata["Name"])
        if name != "mirrorbot-rdk":
            if name in actual:
                raise ValueError(f"Duplicate distribution: {name}")
            actual[name] = distribution.version
    wanted = {item["name"]: item["version"] for item in expected["python_distributions"]}
    if actual != wanted:
        raise ValueError(f"Distribution versions differ: expected={wanted}, actual={actual}")
    for item in expected["numpy_integrity"]:
        with (prefix / item["path"]).open("rb") as stream:
            actual_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual_hash != item["sha256"]:
            raise ValueError(f"NumPy payload changed: {item['path']}")
    print(f"Verified {len(actual_conda)} Conda identities, {len(actual)} distribution versions and four NumPy payload hashes.")
    if args.smoke:
        # Mirror the launcher DLL search path without requiring activation.
        handles = [os.add_dll_directory(str(path)) for path in (prefix, prefix / "Library/bin") if path.is_dir()]
        try:
            import numpy as np
            import cv2
            import pybullet as pb
            import mediapipe as mp
            from PIL import Image
            if int((np.eye(3) @ np.ones((3, 1))).sum()) != 3:
                raise ValueError("NumPy native arithmetic failed")
            if cv2.cvtColor(np.zeros((4, 4, 3), dtype=np.uint8), cv2.COLOR_BGR2RGB).shape != (4, 4, 3):
                raise ValueError("OpenCV native conversion failed")
            if not mp.tasks.vision.HandLandmarkerOptions:
                raise ValueError("MediaPipe Tasks API missing")
            client = pb.connect(pb.DIRECT)
            try:
                pb.setGravity(0, 0, -9.81, physicsClientId=client)
                pb.stepSimulation(physicsClientId=client)
            finally:
                pb.disconnect(physicsClientId=client)
            if Image.new("RGB", (2, 2)).size != (2, 2):
                raise ValueError("Pillow failed")
            print("Native smoke passed: NumPy, one cv2 provider, MediaPipe Tasks import, PyBullet DIRECT connect/step/disconnect, Pillow.")
            print("Camera/GUI/model inference/RDK: not run.")
        finally:
            for handle in handles:
                handle.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
