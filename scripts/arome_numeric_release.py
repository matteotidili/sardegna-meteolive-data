#!/usr/bin/env python3
"""Publish the current AROME numeric packs as replaceable public release assets."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

TAG_PREFIX = "arome-numeric-"
ROOT = Path("data/arome")
FORECAST = ROOT / "forecast.json"
PACK_DIR = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "arome-numeric"


def gh(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], check=check, text=True,
                          capture_output=capture, env=os.environ.copy())


def release_tag(run_time: str, revision: int = 1) -> str:
    run_id = str(run_time).replace("-", "").replace(":", "").replace("Z", "Z")
    return TAG_PREFIX + run_id + (f"-r{revision}" if int(revision) > 1 else "")


def shard_release_tag(run_time: str, leads: list[int]) -> str:
    if not leads or leads != list(range(min(leads), max(leads) + 1)):
        raise ValueError("AROME shard: scadenze non contigue")
    run_id = str(run_time).replace("-", "").replace(":", "").replace("Z", "Z")
    return f"{TAG_PREFIX}{run_id}-h{min(leads):02d}-{max(leads):02d}"


def shard_directory(tag: str, temp_root: Path | None = None) -> Path:
    root = Path(temp_root) if temp_root is not None else Path(os.environ.get("RUNNER_TEMP", tempfile.gettempdir()))
    return root / f"arome-numeric-{tag.removeprefix(TAG_PREFIX)}"


def _release_identity(tag: str) -> tuple[str, int] | None:
    match = re.fullmatch(r"arome-numeric-(\d{8}T\d{6}Z)(?:(?:-r(\d+))|(?:-h\d{2}-\d{2}))?", tag)
    if not match:
        return None
    return match.group(1), int(match.group(2) or 1)


def publish() -> bool:
    manifest = json.loads(FORECAST.read_text(encoding="utf-8"))
    fields = manifest.get("numeric_fields")
    if not isinstance(fields, dict) or len(fields) != 28:
        raise ValueError("AROME numerici: manifest senza i 28 campi codificati")
    shard = manifest.get("numeric_shard") or {}
    tag = str(shard.get("tag") or release_tag(manifest["run_time"], manifest.get("numeric_revision", 1)))
    # Each immutable chunk is written to a run/lead-specific directory by the
    # collector. Keep the legacy path only for old full-run publications.
    pack_dir = shard_directory(tag) if shard.get("tag") else PACK_DIR
    if not pack_dir.is_dir() and pack_dir != PACK_DIR:
        pack_dir = PACK_DIR
    if not pack_dir.is_dir():
        print("AROME numerici: nessun nuovo chunk da pubblicare")
        return False
    paths = sorted([*pack_dir.glob("*.pack"), *pack_dir.glob("*.index.json")])
    expected = {
        Path(str(url).rsplit("/", 1)[-1]).name
        for item in fields.values()
        for url in (item.get("url"), item.get("index_url"))
        if url
    }
    if len(paths) != len(expected) or {p.name for p in paths} != expected:
        raise ValueError("AROME numerici: gli asset locali non corrispondono al manifest")
    for path in paths:
        if not path.is_file() or path.stat().st_size <= 0 or path.stat().st_size >= 2_000_000_000:
            raise ValueError(f"AROME numerici: dimensione asset non valida: {path.name}")
    os.environ.setdefault("GH_TOKEN", os.environ.get("GITHUB_TOKEN", ""))
    view = gh("release", "view", tag, check=False, capture=True)
    if view.returncode != 0:
        gh("release", "create", tag, "--title", "AROME HD · campi numerici " + str(manifest["run_time"]),
           "--notes", "Asset numerici derivati dai pacchetti GRIB2 Open Data di Météo-France. Distribuzione range-readable con codifica e quantizzazione riportate nel manifest.", "--target", "main")
    gh("release", "upload", tag, *[str(p) for p in paths], "--clobber")
    print(f"AROME numerici: caricati {len(paths)} pack per {manifest['run_time']}")
    return True


def releases_to_delete(tags: list[str], current_tag: str) -> list[str]:
    """Keep all immutable chunks for the newest two forecast runs."""
    numeric = [tag for tag in tags if tag.startswith(TAG_PREFIX)]
    identities = {tag: _release_identity(tag) for tag in numeric}
    groups: dict[str, list[str]] = {}
    for tag, identity in identities.items():
        if identity:
            groups.setdefault(identity[0], []).append(tag)
    keep: set[str] = set()
    current_identity = _release_identity(current_tag)
    current_run = current_identity[0] if current_identity else None
    ordered = sorted(groups, reverse=True)
    if current_run in groups:
        ordered = [current_run, *[run for run in ordered if run != current_run]]
    for run in ordered[:2]:
        keep.update(groups[run])
    return [tag for tag in numeric if tag not in keep]


def cleanup() -> None:
    result = subprocess.run(["git", "show", "origin/main:data/arome/forecast.json"],
                            check=True, text=True, capture_output=True)
    manifest = json.loads(result.stdout)
    run_id = str(manifest["run_time"]).replace("-", "").replace(":", "").replace("Z", "Z")
    current_tag = release_tag(manifest["run_time"], manifest.get("numeric_revision", 1))
    result = gh("release", "list", "--limit", "100", "--json", "tagName", "-q", ".[].tagName", capture=True)
    tags = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith(TAG_PREFIX)]
    for tag in releases_to_delete(tags, current_tag):
        gh("release", "delete", tag, "--yes")
        print("AROME numerici: rimossa release oltre la finestra di conservazione", tag)
    print("AROME numerici: release sincronizzata con la corsa", manifest["run_time"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("publish", "cleanup"))
    args = parser.parse_args()
    publish() if args.command == "publish" else cleanup()


if __name__ == "__main__":
    main()
