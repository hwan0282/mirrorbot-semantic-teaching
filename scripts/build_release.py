"""Export tracked working bytes with labeled identity redactions; never publish.

Code, saved Task v1 files and images remain byte-identical. Original evidence
is never rewritten. The public manifest records hashes, not private mappings.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_NAMES = {"AGENTS.md", "CLAUDE.md", "CODEX_MASTER_INSTRUCTIONS.md",
                 "PROMPT_FOR_CODEX_OR_CLAUDE.md", ".env"}
EXCLUDE_PARTS = {".git", ".venv", ".simenv", ".visionenv", "__pycache__",
                 ".pytest_cache", "models", "runs", "outputs", "build", "dist"}
CODE_SUFFIXES = {".py", ".ps1", ".toml", ".yml", ".yaml"}
SECRET_PATTERNS = {
    "private_key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "github_token": re.compile(r"\b(?:ghp_|github_pat_)[A-Za-z0-9_]{30,}\b"),
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "api_token": re.compile(r"(?<![A-Za-z0-9])sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}"),
    "credential_url": re.compile(r"https?://[^\s/\"']+:[^\s@/\"']+@"),
}
# A Windows sandbox can keep another execution account beneath the real user's
# AppData directory. Replacing only the outer home leaves that account visible.
# Match these temporary roots, rather than arbitrary absolute deployment paths.
TEMPORARY_PATH_RULES = (
    (r"(?<![\w])(?:[A-Z]:[\\/]+Users[\\/]+[^\\/\r\n\"'<>]+|USER_HOME)"
     r"[\\/]+AppData[\\/]+Local[\\/]+(?:[^\\/\r\n\"'<>]+[\\/]+)*?Temp(?=[\\/])",
     "TEMP_ROOT"),
    (r"\b[A-Z]:[\\/]+(?:Windows[\\/]+)?Temp(?=[\\/])", "TEMP_ROOT"),
    (r"(?<![\w-])(?:(?:TEMP_ROOT|/tmp|/var/tmp|/private/tmp)[\\/]+)?"
     r"pytest-of-[A-Za-z0-9_.-]+(?:[\\/]+pytest-\d+)?(?=[\\/\s\"'<>]|$)",
     "PYTEST_TEMP_ROOT"),
)


@dataclass(frozen=True)
class Identity:
    prefixes: tuple[tuple[str, str], ...]
    username: str
    hostname: str

    @classmethod
    def current(cls, root: Path):
        home = Path.home()
        return cls(((str(root), "REPO_ROOT"),
                    (str(Path(sys.executable).parent), "PYTHON_ENV"),
                    (str(root.parent.parent), "WORKSPACE_ROOT"),
                    (str(home), "USER_HOME")), home.name, socket.gethostname())


def redact(text: str, identity: Identity) -> tuple[str, dict]:
    counts = Counter()
    rules = []
    for source, label in identity.prefixes:
        variants = {source, source.replace("\\", "/"), source.replace("\\", "\\\\")}
        rules.extend((re.escape(value), label) for value in sorted(variants, key=len, reverse=True) if value)
    rules.extend((re.escape(value), label) for value, label in (
        (identity.hostname, "REDACTED_HOST"), (identity.username, "REDACTED_USER")) if value)
    rules.extend(((r"\b[A-Z]:[\\/]+Users[\\/]+[^\\/\s\"'<>]+", "USER_HOME"),
                  (r"\b(?:LAPTOP|DESKTOP)-[A-Za-z0-9_-]+", "REDACTED_HOST"),
                  (r"\b[A-Z]:[\\/]+(?:下载|Downloads)(?=[\\/])", "DOWNLOADS_ROOT")))
    for pattern, label in rules:
        text, count = re.subn(pattern, lambda match: label, text, flags=re.IGNORECASE)
        counts[label] += count
    # URLs are usable public references, even when their path mentions temp or
    # pytest. The added temporary-path policy applies only outside HTTP(S) URLs.
    parts = re.split(r"(https?://[^\s\"'<>]+)", text, flags=re.IGNORECASE)
    for index in range(0, len(parts), 2):
        for pattern, label in TEMPORARY_PATH_RULES:
            parts[index], count = re.subn(pattern, lambda match: label, parts[index], flags=re.IGNORECASE)
            counts[label] += count
    text = "".join(parts)
    return text, {key: value for key, value in counts.items() if value}


def numeric_signature(value, path=()):
    """Typed numbers, booleans and nulls, including their structural positions."""
    if isinstance(value, dict):
        return [entry for key, item in value.items() for entry in numeric_signature(item, path + (key,))]
    if isinstance(value, list):
        return [entry for index, item in enumerate(value) for entry in numeric_signature(item, path + (index,))]
    if value is None or type(value) in (bool, int, float):
        return [(path, type(value).__name__, value)]
    return []


def xml_metrics(text: str):
    tree = ET.fromstring(text)
    return [(node.tag, key, value) for node in tree.iter() for key, value in node.attrib.items()
            if key in {"tests", "failures", "errors", "skipped", "time"}]


def status_signature(value, path=()):
    if isinstance(value, dict):
        protected = {"status", "event", "success", "expected_outcome", "observed_outcome",
                     "expectation_met", "completed", "automated_expectations_met", "input_kind",
                     "input_mode", "evidence_kind", "mode"}
        return [(path + (key,), item) for key, item in value.items() if key in protected] + [
            entry for key, item in value.items() for entry in status_signature(item, path + (key,))]
    if isinstance(value, list):
        return [entry for index, item in enumerate(value) for entry in status_signature(item, path + (index,))]
    return []


def csv_metrics(text: str):
    rows = list(csv.reader(io.StringIO(text)))
    signature = [("rows", len(rows)), ("header", rows[0] if rows else [])]
    for row_index, row in enumerate(rows[1:], 1):
        signature.append(("width", row_index, len(row)))
        for column, value in enumerate(row):
            try:
                parsed = json.loads(value)
            except ValueError:
                continue
            signature.extend(numeric_signature(parsed, (row_index, column)))
    return signature


def exported_bytes(path: Path, raw: bytes, identity: Identity):
    if path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
        return raw, {}
    text = raw.decode("utf-8-sig")
    if path.suffix.lower() == ".json":
        original = json.loads(text)
        counts = Counter()

        def transform(value):
            if isinstance(value, dict):
                return {key: transform(item) for key, item in value.items()}
            if isinstance(value, list):
                return [transform(item) for item in value]
            if isinstance(value, str):
                cleaned, changes = redact(value, identity)
                counts.update(changes)
                return cleaned
            return value

        cleaned = transform(original)
        if not counts:
            return raw, {}
        if "repro" in path.parts or "examples" in path.parts:
            raise ValueError(f"Tested source/lock contains an identity; fix source before export: {path}")
        if isinstance(original, dict) and set(original) == {"schema_version", "name", "actions"}:
            raise ValueError(f"Saved Task contains an identity; export refused: {path}")
        if (numeric_signature(original) != numeric_signature(cleaned)
                or status_signature(original) != status_signature(cleaned)):
            raise ValueError(f"Evidence measurements or statuses changed: {path}")
        result = (json.dumps(cleaned, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        return result, dict(counts)
    cleaned, counts = redact(text, identity)
    if not counts:
        return raw, {}
    if path.suffix.lower() in CODE_SUFFIXES or "repro" in path.parts or "examples" in path.parts:
        raise ValueError(f"Tested source/lock contains an identity; fix source before export: {path}")
    if path.suffix.lower() == ".xml" and xml_metrics(text) != xml_metrics(cleaned):
        raise ValueError(f"JUnit measurements changed: {path}")
    if path.suffix.lower() == ".csv" and csv_metrics(text) != csv_metrics(cleaned):
        raise ValueError(f"CSV measurements changed: {path}")
    return cleaned.encode("utf-8"), counts


def findings(text: str, identity: Identity) -> list[str]:
    result = [name for name, pattern in SECRET_PATTERNS.items() if pattern.search(text)]
    if redact(text, identity)[0] != text:
        result.append("personal_identity_or_path")
    return result


def export_files(root: Path, destination: Path, paths: list[str], identity: Identity,
                 commit: str = "test-fixture", source_clean: bool | None = None) -> dict:
    if destination.exists():
        raise ValueError("Output exists; choose a new directory to preserve previous results")
    destination.mkdir(parents=True, exist_ok=False)
    manifest = {"schema_version": 1, "source_commit": commit,
                "source_worktree_clean": source_clean,
                "source_bytes": "tracked working-tree bytes; historical Git blobs may normalize CRLF",
                "created_utc": datetime.now(timezone.utc).isoformat(),
                "redaction_policy": "identity strings only; typed JSON metrics and JUnit measurements preserved; "
                                    "saved Tasks/images untouched; private original hashes are retained",
                "files": [], "excluded": [], "completed": False}
    for name in sorted(paths):
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unsafe tracked path")
        if (relative.name in EXCLUDE_NAMES or any(part in EXCLUDE_PARTS or part.endswith(".egg-info") for part in relative.parts)
                or relative.name.startswith("runtime.") and relative.name.endswith(".local.json")
                or relative.suffix.lower() in {".task", ".bin", ".pt", ".pth", ".onnx", ".hbm", ".tflite",
                                               ".safetensors", ".whl", ".conda", ".dll", ".pyd", ".exe",
                                               ".ttf", ".otf", ".mp4", ".gif", ".zip"}):
            manifest["excluded"].append(relative.as_posix())
            continue
        raw = (root / relative).read_bytes()
        public, changes = exported_bytes(relative, raw, identity)
        if relative.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            problems = findings(public.decode("utf-8-sig"), identity)
            if problems:
                raise ValueError(f"Public scan rejected {relative}: {', '.join(problems)}")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(public)
        manifest["files"].append({"path": relative.as_posix(),
            "original_sha256": hashlib.sha256(raw).hexdigest(),
            "exported_sha256": hashlib.sha256(public).hexdigest(),
            "redacted": bool(changes), "rules": changes})
    manifest["completed"] = True
    (destination / "PUBLIC_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (destination / "SANITIZATION.md").write_text(
        "# Public evidence derivative\n\nThis tree is a local, unpublished release candidate. "
        "Identity/path strings in documents and evidence were replaced with role markers. "
        "Historical commands with markers are provenance, not directly executable instructions; use README. "
        "Measurements, failures, source labels and manual-test status are retained. "
        "Task files and images are byte-identical. Original evidence remains in the private working tree. "
        "PUBLIC_MANIFEST.json records original and exported SHA-256 values and rule counts; "
        "it intentionally contains no private replacement mapping. "
        "Its original hashes describe private originals, not the redacted files. "
        "Git history, environments, weights, local configuration and internal handoffs are excluded. "
        "Credential scanning uses finite patterns and is not a proof that every possible secret is absent. "
        "No source license was selected and no public push occurred.\n", encoding="utf-8")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8").split("\0")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    clean = not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
    result = export_files(ROOT, args.output_dir.resolve(), [path for path in paths if path], Identity.current(ROOT), commit, clean)
    print(f"Exported {len(result['files'])} files; redacted {sum(row['redacted'] for row in result['files'])}; "
          f"excluded {len(result['excluded'])}; nothing published")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
