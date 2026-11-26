"""Public derivatives must retain measured failures and immutable fixtures."""

import importlib.util
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pytest


@pytest.fixture
def release():
    spec = importlib.util.spec_from_file_location("release_export_under_test", Path(__file__).parents[1] / "scripts/build_release.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def identity(release):
    return release.Identity((("/private/reviewer/project", "REPO_ROOT"),
                             ("/private/reviewer", "USER_HOME")), "reviewer", "DEVBOX_123")


def test_json_derivative_preserves_failures_metrics_and_manual_status(release):
    source = {"path": "/private/reviewer/project/failed.json", "hostname": "DEVBOX_123",
              "trials": [{"success": False, "observed_outcome": "execution_failure", "target_m": [.9, 0, .07],
                          "target_error_m": None, "elapsed_s": .123}],
              "manual_webcam": {"status": "not_run_this_phase", "observations": 0}}
    raw = (json.dumps(source, indent=2) + "\r\n").encode()
    public, changes = release.exported_bytes(Path("results.json"), raw, identity(release))
    data = json.loads(public)
    assert data["trials"] == source["trials"] and data["manual_webcam"] == source["manual_webcam"]
    assert data["path"] == "REPO_ROOT/failed.json" and data["hostname"] == "REDACTED_HOST"
    assert changes and "reviewer" not in public.decode()


def test_task_and_image_original_bytes_are_preserved_and_private_task_is_refused(release):
    task = {"schema_version": 1, "name": "taught", "actions": [{"action": "pick", "object_id": "red_cube"},
                                                              {"action": "place", "zone_id": "zone_B"}]}
    raw = (json.dumps(task, indent=4) + "\r\n").encode()
    assert release.exported_bytes(Path("task.json"), raw, identity(release)) == (raw, {})
    image = b"\xff\xd8byte-preserved-image-fixture\xff\xd9"
    assert release.exported_bytes(Path("image.jpg"), image, identity(release)) == (image, {})
    task["name"] = "reviewer private task"
    with pytest.raises(ValueError, match="Saved Task"):
        release.exported_bytes(Path("task.json"), json.dumps(task).encode(), identity(release))


def test_junit_and_csv_keep_numeric_measurements_and_failure_nodes(release):
    xml = '<testsuites><testsuite hostname="DEVBOX_123" tests="2" failures="1" time=".42"><testcase time=".2"><failure>failed at /private/reviewer/file.py</failure></testcase></testsuite></testsuites>'
    public, _ = release.exported_bytes(Path("pytest.xml"), xml.encode(), identity(release))
    assert release.xml_metrics(xml) == release.xml_metrics(public.decode())
    assert len(ET.fromstring(public).findall(".//failure")) == 1
    ledger = 'case_id,success,error_m,reason\r\nnegative,false,0.123,/private/reviewer/file.py\r\n'
    public, _ = release.exported_bytes(Path("results.csv"), ledger.encode(), identity(release))
    assert release.csv_metrics(ledger) == release.csv_metrics(public.decode())
    assert 'negative,false,0.123,' in public.decode()


def test_export_manifest_omits_private_mapping_excludes_internal_files_and_never_overwrites(tmp_path, release):
    root, dest = tmp_path / "private", tmp_path / "public"
    root.mkdir()
    (root / "notes.md").write_text("failed on DEVBOX_123 at /private/reviewer/project/run", encoding="utf-8")
    (root / "CODEX_MASTER_INSTRUCTIONS.md").write_text("private handoff", encoding="utf-8")
    (root / "model.bin").write_bytes(b"not-for-source-release")
    report = release.export_files(root, dest, ["notes.md", "CODEX_MASTER_INSTRUCTIONS.md", "model.bin"], identity(release))
    assert report["excluded"] == ["CODEX_MASTER_INSTRUCTIONS.md", "model.bin"]
    assert not (dest / "model.bin").exists()
    assert not (dest / "CODEX_MASTER_INSTRUCTIONS.md").exists()
    assert report["files"][0]["original_sha256"] != report["files"][0]["exported_sha256"]
    assert "reviewer" not in (dest / "PUBLIC_MANIFEST.json").read_text(encoding="utf-8")
    assert "DEVBOX_123" not in (dest / "PUBLIC_MANIFEST.json").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="Output exists"):
        release.export_files(root, dest, ["notes.md"], identity(release))


def test_credential_or_identity_in_tested_source_cannot_be_silently_exported(tmp_path, release):
    root = tmp_path / "source"; root.mkdir()
    secret = "ghp_" + "A" * 36  # Synthetic token, assembled to avoid embedding credentials.
    (root / "secret.txt").write_text(secret, encoding="utf-8")
    with pytest.raises(ValueError, match="github_token"):
        release.export_files(root, tmp_path / "rejected", ["secret.txt"], identity(release))
    assert not (tmp_path / "rejected/secret.txt").exists()
    with pytest.raises(ValueError, match="Tested source"):
        release.exported_bytes(Path("app.py"), b"path = '/private/reviewer/project'", identity(release))
    for path in (Path("examples/scene.json"), Path("repro/audit.json")):
        with pytest.raises(ValueError, match="Tested source"):
            release.exported_bytes(path, b'{"path":"/private/reviewer/project"}', identity(release))


def sandbox_temp_path(separator):
    # Assemble synthetic paths so tested source itself contains no private path.
    return separator.join(("USER_HOME", "AppData", "Local", "execution", "profiles",
                           "sandbox-account", "Temp"))


@pytest.mark.parametrize("separator", ("/", "\\", "\\\\"), ids=["forward-slash", "backslash", "escaped-backslash"])
def test_nested_execution_account_and_fixture_roots_are_redacted(release, separator):
    prefix = sandbox_temp_path(separator)
    path = separator.join((prefix, "pytest-of-" + "fixture-owner", "pytest-42", "test_failure", "task.json"))
    public, changes = release.redact(path, identity(release))
    assert public == separator.join(("PYTEST_TEMP_ROOT", "test_failure", "task.json"))
    assert changes == {"TEMP_ROOT": 1, "PYTEST_TEMP_ROOT": 1}
    assert release.findings(path, identity(release)) == ["personal_identity_or_path"]
    assert release.findings(public, identity(release)) == []
    build = separator.join((prefix, "pip-build-fixture", "overlay", "module.py"))
    public, changes = release.redact(build, identity(release))
    assert public == separator.join(("TEMP_ROOT", "pip-build-fixture", "overlay", "module.py"))
    assert changes == {"TEMP_ROOT": 1}


@pytest.mark.parametrize("parts", (
    ("C:", "Users", "other-owner", "AppData", "Local", "Temp"),
    ("C:", "Windows", "Temp"),
    ("C:", "Temp"),
    ("", "tmp"),
    ("", "var", "tmp"),
    ("", "private", "tmp"),
))
def test_temporary_fixture_owner_does_not_depend_on_current_identity(release, parts):
    path = "/".join((*parts, "pytest-of-" + "previous-owner", "pytest-9", "case"))
    public, changes = release.redact(path, identity(release))
    assert public == "PYTEST_TEMP_ROOT/case"
    assert changes["PYTEST_TEMP_ROOT"] == 1


def test_temporary_path_rules_preserve_public_urls_and_deployment_commands(release):
    text = "\n".join((
        "https://developer.d-robotics.cc/rdk_x_doc/en/Quick_start/download",
        "https://example.org/tmp/pytest-of-public/pytest-2/source",
        "https://example.org/C:/Windows/Temp/reference",
        "python3 /opt/rdk/hand_landmarks.py --model /home/robot/models/hand.bin",
        "cp /tmp/model.bin /usr/local/share/models/model.bin",
        "sandbox restrictions; a temporary build failed; 1 failed, 2 passed",
    ))
    assert release.redact(text, identity(release)) == (text, {})


def test_temporary_path_export_preserves_failures_status_hashes_and_original_bytes(tmp_path, release):
    root, dest = tmp_path / "old-candidate", tmp_path / "new-candidate"
    root.mkdir()
    task = {"schema_version": 1, "name": "taught", "actions": [
        {"action": "pick", "object_id": "red_cube"}, {"action": "place", "zone_id": "zone_B"}]}
    task_raw = (json.dumps(task, indent=4) + "\r\n").encode()
    (root / "task.json").write_bytes(task_raw)
    path = sandbox_temp_path("/") + "/pip-build-fixture/module.py"
    report = {"path": path, "task_sha256": "ab" * 32, "success": False,
              "status": "execution_failure", "elapsed_s": .123, "error_m": None,
              "manual_webcam": {"status": "not_run_this_phase", "observations": 0}}
    report_raw = (json.dumps(report) + "\r\n").encode()
    (root / "failed.json").write_bytes(report_raw)
    manifest = release.export_files(root, dest, ["task.json", "failed.json"], identity(release))
    public = json.loads((dest / "failed.json").read_bytes())
    assert public.pop("path") == "TEMP_ROOT/pip-build-fixture/module.py"
    assert public == {key: value for key, value in report.items() if key != "path"}
    assert (root / "failed.json").read_bytes() == report_raw
    assert (root / "task.json").read_bytes() == (dest / "task.json").read_bytes() == task_raw
    assert next(row for row in manifest["files"] if row["path"] == "failed.json")["rules"] == {"TEMP_ROOT": 1}
    for source in (Path("app.py"), Path("repro/lock.txt"), Path("examples/scene.json")):
        with pytest.raises(ValueError, match="Tested source"):
            release.exported_bytes(source, report_raw, identity(release))
    task["name"] = path
    with pytest.raises(ValueError, match="Saved Task"):
        release.exported_bytes(Path("task.json"), json.dumps(task).encode(), identity(release))
