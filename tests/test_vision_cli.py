"""CLI source/validation tests; these do not access a camera or run inference."""

import hashlib
import importlib.util
import io
from pathlib import Path
import sys
from types import ModuleType

import pytest

from mirrorbot.cli import ROOT, main


@pytest.fixture
def app_calls(monkeypatch):
    calls = []
    module = ModuleType("mirrorbot.app")

    def run_app(args):
        calls.append(args)
        return 0

    module.run_app = run_app
    monkeypatch.setitem(sys.modules, "mirrorbot.app", module)
    return calls


def test_teach_defaults_to_camera_with_existing_task_schema_paths(app_calls):
    assert main(["teach"]) == 0
    args = app_calls[0]
    assert args.camera == 0
    assert not args.manual and args.events is None and args.video is None
    assert not args.preview_only and not args.headless
    assert args.model == ROOT / "models/hand_landmarker.task"
    assert args.task == ROOT / "runs/taught-task.json"
    assert args.calibration == ROOT / "runs/calibration.json"
    assert args.log == ROOT / "runs/last-session.json"
    assert args.max_seconds == 0


def test_events_are_always_labelled_manual_and_support_headless(app_calls):
    assert main(["teach", "--events", "events.json", "--headless"]) == 0
    args = app_calls[0]
    assert args.manual
    assert args.events == Path("events.json")
    assert args.video is None
    assert args.headless


def test_bounded_headless_preview_keeps_camera_arguments(app_calls):
    assert main(["hand-preview", "--camera", "2", "--headless", "--max-seconds", "3.5"]) == 0
    args = app_calls[0]
    assert args.preview_only and args.camera == 2
    assert args.max_seconds == 3.5
    assert not args.manual


def test_video_and_custom_output_paths_are_forwarded(app_calls):
    assert main(["teach", "--video", "hand.mp4", "--model", "hand.task", "--task", "save.json",
                 "--calibration", "calibration.json", "--log", "evidence.json"]) == 0
    args = app_calls[0]
    assert args.video == Path("hand.mp4") and not args.manual
    assert args.model == Path("hand.task")
    assert args.task == Path("save.json")
    assert args.calibration == Path("calibration.json")
    assert args.log == Path("evidence.json")


@pytest.mark.parametrize("arguments", [
    ["teach", "--headless"],
    ["teach", "--manual", "--headless", "--max-seconds", "1"],
    ["hand-preview", "--headless"],
    ["hand-preview", "--max-seconds", "-1"],
    ["hand-preview", "--max-seconds", "nan"],
    ["teach", "--camera", "-1"],
])
def test_invalid_sessions_fail_before_starting_app(app_calls, arguments, capsys):
    with pytest.raises(SystemExit) as caught:
        main(arguments)
    assert caught.value.code == 1
    assert app_calls == []
    assert "Error:" in capsys.readouterr().err


@pytest.mark.parametrize("arguments", [
    ["teach", "--events", "events.json", "--camera", "0"],
    ["teach", "--events", "events.json", "--video", "hand.mp4"],
    ["teach", "--manual", "--video", "hand.mp4"],
])
def test_camera_video_manual_and_events_cannot_be_mixed(app_calls, arguments):
    with pytest.raises(SystemExit) as caught:
        main(arguments)
    assert caught.value.code == 2
    assert app_calls == []


@pytest.fixture
def fetch_module():
    script = ROOT / "scripts/fetch_hand_model.py"
    spec = importlib.util.spec_from_file_location("mirrorbot_test_fetch_hand_model", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_verified_asset_is_not_downloaded_again(fetch_module, monkeypatch, tmp_path):
    payload = b"verified asset fixture"
    model = tmp_path / "hand.task"
    model.write_bytes(payload)
    monkeypatch.setattr(fetch_module, "MODEL_SHA256", hashlib.sha256(payload).hexdigest())

    def forbidden_download(*args, **kwargs):
        raise AssertionError("Verified existing file should require no network")

    assert not fetch_module.ensure_model(model, opener=forbidden_download)
    assert model.read_bytes() == payload


def test_bad_download_preserves_existing_asset_and_cleans_temporary(fetch_module, tmp_path):
    model = tmp_path / "hand.task"
    model.write_bytes(b"existing local data")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        fetch_module.ensure_model(model, opener=lambda *args, **kwargs: io.BytesIO(b"bad download"))
    assert model.read_bytes() == b"existing local data"
    assert list(tmp_path.glob("*.download")) == []


def test_verified_download_atomically_replaces_corrupt_asset(fetch_module, monkeypatch, tmp_path):
    payload = b"expected downloaded asset fixture"
    model = tmp_path / "hand.task"
    model.write_bytes(b"corrupt")
    monkeypatch.setattr(fetch_module, "MODEL_SHA256", hashlib.sha256(payload).hexdigest())
    assert fetch_module.ensure_model(model, opener=lambda *args, **kwargs: io.BytesIO(payload))
    assert model.read_bytes() == payload
    assert list(tmp_path.glob("*.download")) == []
