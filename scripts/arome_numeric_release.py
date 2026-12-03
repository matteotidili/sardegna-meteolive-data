#!/usr/bin/env python3
"""Publish the current AROME numeric packs as replaceable public release assets."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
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


def _release_identity(tag: str) -> tuple[str, int] | None:
    match = re.fullmatch(r"arome-numeric-(\d{8}T\d{6}Z)(?:-r(\d+))?", tag)
    if not match:
        return None
    return match.group(1), int(match.group(2) or 1)


def publish() -> bool:
    if not PACK_DIR.is_dir():
        print("AROME numerici: nessun nuovo run da pubblicare")
        return False
    manifest = json.loads(FORECAST.read_text(encoding="utf-8"))
    fields = manifest.get("numeric_fields")
    if not isinstance(fields, dict) or len(fields) != 28:
        raise ValueError("AROME numerici: manifest senza i 28 campi codificati")
    tag = release_tag(manifest["run_time"], manifest.get("numeric_revision", 1))
    paths = sorted([*PACK_DIR.glob("*.pack"), *PACK_DIR.glob("*.index.json")])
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
    """Keep the current immutable revision and one release from the prior run."""
    numeric = [tag for tag in tags if tag.startswith(TAG_PREFIX)]
    identities = {tag: _release_identity(tag) for tag in numeric}
    groups: dict[str, list[str]] = {}
    for tag, identity in identities.items():
        if identity:
            groups.setdefault(identity[0], []).append(tag)
    keep: set[str] = set()
    current_identity = _release_identity(current_tag)
    current_run = current_identity[0] if current_identity else None
    if current_tag in numeric:
        keep.add(current_tag)
        prior_runs = sorted((run for run in groups if run != current_run), reverse=True)
        if prior_runs:
            keep.add(max(groups[prior_runs[0]], key=lambda tag: identities[tag][1]))
    else:
        if current_run in groups:
            keep.add(max(groups[current_run], key=lambda tag: identities[tag][1]))
        other_runs = sorted((run for run in groups if run != current_run), reverse=True)
        remaining = 1 if keep else 2
        for run in other_runs[:remaining]:
            keep.add(max(groups[run], key=lambda tag: identities[tag][1]))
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
