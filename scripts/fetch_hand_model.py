"""Download the official version-1 Hand Landmarker bundle and verify SHA-256.

The official model card identifies Apache License 2.0:
https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Hand%20Tracking%20(Lite_Full)%20with%20Fairness%20Oct%202021.pdf
The downloaded model stays outside version control (see .gitignore).
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen


MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
DEFAULT_MODEL = Path(__file__).resolve().parents[1] / "models" / "hand_landmarker.task"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_model(destination: Path, *, opener=urlopen) -> bool:
    """Return True after download, False for an already verified local asset."""
    destination = Path(destination)
    if destination.is_file() and file_sha256(destination) == MODEL_SHA256:
        return False
    if destination.exists() and not destination.is_file():
        raise ValueError(f"Model destination is not a file: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix=destination.name + ".", suffix=".download",
                                         dir=destination.parent, delete=False) as sink:
            temporary = Path(sink.name)
            request = Request(MODEL_URL, headers={"User-Agent": "MirrorBot-model-fetch/1.0"})
            with opener(request, timeout=30) as response:
                total = 0
                for chunk in iter(lambda: response.read(65536), b""):
                    total += len(chunk)
                    if total > 16 * 1024 * 1024:
                        raise ValueError("Official model response exceeds the expected size bound")
                    sink.write(chunk)
        actual = file_sha256(temporary)
        if actual != MODEL_SHA256:
            raise ValueError(f"Model SHA-256 mismatch: expected {MODEL_SHA256}, received {actual}")
        os.replace(temporary, destination)
        temporary = None
        return True
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    try:
        downloaded = ensure_model(args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    print(f"{'Downloaded and verified' if downloaded else 'Already verified'}: {args.output}")
    print(f"SHA256: {MODEL_SHA256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
