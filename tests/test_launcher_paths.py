"""Real PowerShell path regressions; forwarding probes never open input devices."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from mirrorbot.domain.scene_definition import DEFAULT_SCENE


ROOT = Path(__file__).resolve().parents[1]
SHELLS = list(dict.fromkeys(filter(None, (shutil.which("powershell"), shutil.which("pwsh")))))
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell launchers")


@pytest.fixture(params=SHELLS or [None], ids=lambda path: Path(path).stem if path else "unavailable")
def shell(request):
    if request.param is None:
        pytest.skip("PowerShell unavailable")
    return request.param


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def run_launcher(shell, script, caller, stale_directory, arguments, *, env=None):
    # Deliberately reproduce an interactive Set-Location after the host process
    # started elsewhere. These are separate directories, not merely cwd=caller.
    stale_directory.mkdir(parents=True, exist_ok=True)
    caller.mkdir(parents=True, exist_ok=True)
    command = (
        "$ErrorActionPreference = 'Stop'; "
        f"[Environment]::CurrentDirectory = {ps_quote(stale_directory)}; "
        f"Set-Location -LiteralPath {ps_quote(caller)}; "
        "if ([Environment]::CurrentDirectory -eq (Get-Location).ProviderPath) "
        "{ throw 'The regression did not create distinct PowerShell and .NET locations' }; "
        f"& {ps_quote(script)} {arguments}"
    )
    completed = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
        cwd=stale_directory, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return completed


def probe_project(tmp_path):
    project = tmp_path / "launcher project"
    project.mkdir()
    for name in ("Start-Demo.ps1", "Start-Teaching.ps1"):
        shutil.copyfile(ROOT / name, project / name)
    package = project / "src" / "mirrorbot"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "__main__.py").write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "Path(os.environ['MIRRORBOT_LAUNCHER_CAPTURE']).write_text(\n"
        "    json.dumps({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'python': sys.executable}),\n"
        "    encoding='utf-8')\n",
        encoding="utf-8",
    )
    captured = tmp_path / "forwarded.json"
    env = dict(os.environ, MIRRORBOT_LAUNCHER_CAPTURE=str(captured))
    return project, captured, env


@pytest.mark.parametrize("preview", [False, True], ids=["events-teaching", "video-preview"])
def test_teaching_file_paths_use_powershell_location_before_project_push(shell, tmp_path, preview):
    project, captured, env = probe_project(tmp_path)
    caller = tmp_path / "caller 中文's files" / "nested"
    paths = {"Model": "not downloaded model.task", "Task": "new outputs/task.json",
             "Calibration": "new outputs/calibration.json", "Log": "new outputs/session.json"}
    paths.update({"Video": "recorded input.mp4"} if preview else
                 {"Events": "manual events.json", "SceneConfig": "custom scene.json"})
    # An absolute interpreter isolates the file-argument defect from prefix
    # resolution. Output paths intentionally do not exist yet.
    arguments = f"-EnvironmentPrefix {ps_quote(Path(sys.executable).parent)} -Headless "
    arguments += " ".join(f"-{name} {ps_quote(value)}" for name, value in paths.items())
    if preview:
        arguments += " -Preview -MaxSeconds 0.25"
    run_launcher(shell, project / "Start-Teaching.ps1", caller,
                 tmp_path / "old process directory", arguments, env=env)
    observed = json.loads(captured.read_text(encoding="utf-8"))
    argv = observed["argv"]
    assert argv[0] == ("hand-preview" if preview else "teach")
    assert "--headless" in argv and "--camera" not in argv
    for name, relative in paths.items():
        option = "--scene-config" if name == "SceneConfig" else "--" + name.lower()
        assert Path(argv[argv.index(option) + 1]) == caller / relative
    assert Path(observed["cwd"]) == project
    if preview:
        assert argv[argv.index("--max-seconds") + 1] == "0.25"


@pytest.mark.parametrize("launcher,config_name", [
    ("Start-Demo.ps1", "runtime.local.json"),
    ("Start-Teaching.ps1", "runtime.vision.local.json"),
])
@pytest.mark.parametrize("relative_config", [True, False], ids=["relative-prefix", "absolute-prefix"])
def test_local_config_prefix_uses_config_directory(shell, tmp_path, launcher, config_name, relative_config):
    project, captured, env = probe_project(tmp_path)
    prefix = Path(sys.executable).parent
    configured = os.path.relpath(prefix, project) if relative_config else str(prefix)
    (project / config_name).write_text(json.dumps({"environment_prefix": configured}), encoding="utf-8")
    arguments = "-Headless" + (" -Manual" if launcher == "Start-Teaching.ps1" else "")
    run_launcher(shell, project / launcher, tmp_path / "caller" / "nested",
                 tmp_path / "old" / "process" / "directory", arguments, env=env)
    observed = json.loads(captured.read_text(encoding="utf-8"))
    assert Path(observed["python"]) == Path(sys.executable)
    assert Path(observed["cwd"]) == project
    if launcher == "Start-Teaching.ps1":
        assert "--headless" in observed["argv"]
    else:
        assert "--gui" not in observed["argv"]


def test_real_headless_demo_uses_relative_environment_after_set_location(shell, tmp_path):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    caller = tmp_path / "demo caller"
    completed = run_launcher(
        shell, ROOT / "Start-Demo.ps1", caller, ROOT,
        f"-EnvironmentPrefix {ps_quote(os.path.relpath(Path(sys.executable).parent, caller))} -Headless",
    )
    assert "Result: 1/1 successful trials." in completed.stdout


def test_real_events_teaching_resolves_all_relative_paths_after_set_location(shell, tmp_path):
    pytest.importorskip("pybullet")
    pytest.importorskip("pybullet_data")
    caller = tmp_path / "teaching caller" / "nested"
    caller.mkdir(parents=True)
    events = caller / "manual events.json"
    events.write_bytes((ROOT / "examples/teaching_zone_A_events.json").read_bytes())
    definition = DEFAULT_SCENE.as_dict()
    zone = next(item for item in definition["destinations"] if item["id"] == "zone_A")
    zone.update(center_m=[0.48, -0.20, 0.07], half_extent_m=0.06)
    (caller / "custom scene.json").write_text(json.dumps(definition), encoding="utf-8")
    calibration = {"x_min": 0.05, "y_min": 0.06, "x_max": 0.95, "y_max": 0.96, "mirror_x": False}
    (caller / "calibration.json").write_text(json.dumps(calibration), encoding="utf-8")
    arguments = (
        f"-EnvironmentPrefix {ps_quote(os.path.relpath(Path(sys.executable).parent, caller))} "
        "-Headless -Events 'manual events.json' -Task 'saved task.json' "
        "-Calibration 'calibration.json' -Log 'session log.json' "
        "-Model 'unused model.task' -SceneConfig 'custom scene.json'"
    )
    run_launcher(shell, ROOT / "Start-Teaching.ps1", caller, ROOT, arguments)
    report = json.loads((caller / "session log.json").read_text(encoding="utf-8"))
    assert (caller / "saved task.json").is_file()
    assert report["scene_definition"] == definition
    assert report["calibration"] == calibration
    assert report["selected_zone"] == "zone_A"
    assert len(report["executions"]) == 2
    for execution in report["executions"]:
        assert execution["result"]["success"], execution["result"]["failure_reason"]
        assert execution["result"]["target_m"] == [0.48, -0.20, 0.07]
        assert execution["camera_reads_during"] == 0
    assert report["events"][-1]["event"] == "application_closed"
