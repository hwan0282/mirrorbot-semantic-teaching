"""Capture a Windows/Python 3.11 environment without exporting local URLs.

Run with the source environment's Python. Outputs go to a NEW directory.
The wheelhouse is a local input, never copied into the repository.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import email
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import platform
import re
import sys
from urllib.parse import urlsplit
import zipfile


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def wheel_inventory(folder: Path) -> dict:
    result = {}
    for path in sorted(folder.glob("*.whl")):
        with zipfile.ZipFile(path) as archive:
            entries = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
            if len(entries) != 1:
                raise ValueError(f"Wheel has ambiguous metadata: {path.name}")
            archive_metadata = archive.read(entries[0])
            info = email.message_from_bytes(archive_metadata)
        key = (normalized(info["Name"]), info["Version"])
        if key in result:
            raise ValueError(f"Duplicate wheel for {key}")
        result[key] = {"filename": path.name, "sha256": sha256(path), "bytes": path.stat().st_size,
                       "metadata_sha256": hashlib.sha256(archive_metadata).hexdigest()}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--wheelhouse", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 11):
        parser.error("This capture is restricted to Windows and Python 3.11")
    if args.output_dir.exists():
        parser.error("Output directory exists; preserve the previous capture")
    prefix = Path(sys.prefix)
    paths = sorted((prefix / "conda-meta").glob("*.json"))
    if not paths:
        raise ValueError("Run this script with the prepared Conda environment")
    wheels = wheel_inventory(args.wheelhouse)
    records, sources, owners, expected_files = [], [], {}, {}
    for path in paths:
        record = json.loads(path.read_text(encoding="utf-8"))
        address = urlsplit(record["url"])
        if (address.scheme != "https" or address.hostname != "conda.anaconda.org"
                or not address.path.startswith("/conda-forge/") or address.username
                or address.password or address.query or address.fragment
                or record["subdir"] not in ("win-64", "noarch")):
            raise ValueError(f"Unexpected Conda URL for {record['name']}")
        if not re.fullmatch(r"[a-f0-9]{32}", record["md5"]) or not re.fullmatch(r"[a-f0-9]{64}", record["sha256"]):
            raise ValueError(f"Missing archive hashes for {record['name']}")
        records.append({key: record[key] for key in ("name", "version", "build", "subdir", "url", "md5", "sha256")})
        sources.append({"file": "conda-meta/" + path.name, "sha256": sha256(path)})
        for item in record.get("files", []):
            owners.setdefault(item.replace("\\", "/").casefold(), set()).add(record["name"])
        for item in record.get("paths_data", {}).get("paths", []):
            expected_files[item["_path"].replace("\\", "/").casefold()] = item.get("sha256_in_prefix") or item.get("sha256")

    distributions, excluded, pip_lines, critical = [], [], [], []
    for distribution in sorted(metadata.distributions(), key=lambda item: normalized(item.metadata["Name"])):
        name, version = normalized(distribution.metadata["Name"]), distribution.version
        if name == "mirrorbot-rdk":
            excluded.append({"name": name, "version": version, "metadata_name": Path(distribution._path).name,
                             "reason": "Project installed separately from source; editable/local URLs excluded"})
            continue
        folder = Path(distribution._path)
        relative = folder.relative_to(prefix).as_posix()
        claimed = set()
        marker = relative.casefold() + "/"
        for entry, packages in owners.items():
            if entry == relative.casefold() or entry.startswith(marker):
                claimed.update(packages)
        installer = (distribution.read_text("INSTALLER") or "").strip()
        if installer == "pip" and claimed:
            raise ValueError(f"Pip overlaid Conda-owned distribution: {name}")
        owner = "conda" if claimed else "pip" if installer == "pip" else "unknown"
        if owner == "unknown":
            raise ValueError(f"Unknown distribution ownership: {name}")
        source_files = {}
        for basename in ("METADATA", "PKG-INFO", "INSTALLER", "RECORD", "WHEEL"):
            item = folder / basename
            if item.is_file():
                source_files[basename] = sha256(item)
        row = {"name": name, "version": version, "owner": owner, "conda_packages": sorted(claimed),
               "installer": installer or None, "metadata_directory": relative, "metadata_sha256": source_files}
        if owner == "pip":
            row["wheel"] = wheels[(name, version)]
            if source_files["METADATA"] != row["wheel"]["metadata_sha256"]:
                raise ValueError(f"Cached wheel metadata differs from the installed distribution: {name}")
            pip_lines.append(f"{name}=={version} --hash=sha256:{row['wheel']['sha256']}")
        distributions.append(row)

    # NumPy can be silently replaced by pip even when a stale conda-meta entry
    # remains. Verify its live implementation and metadata, not just the name.
    numpy_record = next(record for record in records if record["name"] == "numpy")
    for relative in ("Lib/site-packages/numpy/__init__.py",
                     "Lib/site-packages/numpy/_core/_multiarray_umath.cp311-win_amd64.pyd",
                     f"Lib/site-packages/numpy-{numpy_record['version']}.dist-info/INSTALLER",
                     f"Lib/site-packages/numpy-{numpy_record['version']}.dist-info/METADATA"):
        actual = sha256(prefix / relative)
        expected = expected_files[relative.casefold()]
        if actual != expected:
            raise ValueError(f"Conda-owned NumPy payload changed: {relative}")
        critical.append({"path": relative, "sha256": actual, "matches_conda_sha256_in_prefix": True})

    history = prefix / "conda-meta/history"
    explicit = "# platform: win-64\n# Conda records only; install pip overlay separately.\n@EXPLICIT\n"
    explicit += "".join(f"{r['url']}#{r['md5']}\n" for r in sorted(records, key=lambda item: item["name"]))
    pip_lock = "# Windows CPython 3.11 pip-owned overlay only.\n# Install after the Conda explicit lock, with --no-deps --require-hashes.\n"
    pip_lock += "\n".join(sorted(pip_lines)) + "\n"
    audit = {"schema_version": 1, "captured_utc": datetime.now(timezone.utc).isoformat(),
             "platform": "win-64", "python": platform.python_version(),
             "python_implementation": platform.python_implementation(),
             "conda_packages": records, "python_distributions": distributions,
             "excluded_project_metadata": excluded, "numpy_integrity": critical,
             "source_metadata": {"conda_history_sha256": sha256(history), "conda_records": sources},
             "conda_package_count": len(records), "pip_distribution_count": len(pip_lines),
             "scope": "Same-host Windows snapshot; no camera, GUI, model inference or RDK validation"}
    args.output_dir.mkdir(parents=True, exist_ok=False)
    (args.output_dir / "conda-win-64.explicit.txt").write_text(explicit, encoding="utf-8", newline="\n")
    (args.output_dir / "pip-win-64.lock.txt").write_text(pip_lock, encoding="utf-8", newline="\n")
    (args.output_dir / "environment-audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Captured {len(records)} Conda packages and {len(pip_lines)} pip distributions; NumPy payload verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
