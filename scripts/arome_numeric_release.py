#!/usr/bin/env python3
"""Publish the current AROME numeric packs as replaceable public release assets."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

TAG_PREFIX = "arome-numeric-"
ROOT = Path("data/arome")
FORECAST = ROOT / "forecast.json"
PACK_DIR = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "arome-numeric"


def gh(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["gh", *args], check=check, text=True,
                          capture_output=capture, env=os.environ.copy())


def publish() -> bool:
    if not PACK_DIR.is_dir():
        print("AROME numerici: nessun nuovo run da pubblicare")
        return False
    manifest = json.loads(FORECAST.read_text(encoding="utf-8"))
    fields = manifest.get("numeric_fields")
    if not isinstance(fields, dict) or len(fields) != 28:
        raise ValueError("AROME numerici: manifest senza i 28 campi codificati")
    tag = TAG_PREFIX + str(manifest["run_time"]).replace("-", "").replace(":", "").replace("Z", "Z")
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
    """Keep the published run and one previous immutable run for stale clients."""
    candidates = sorted(
        (tag for tag in tags if tag.startswith(TAG_PREFIX) and tag != current_tag),
        reverse=True,
    )
    keep = {current_tag} if current_tag in tags else set()
    keep.update(candidates[:1] if keep else candidates[:2])
    return [tag for tag in tags if tag.startswith(TAG_PREFIX) and tag not in keep]


def cleanup() -> None:
    result = subprocess.run(["git", "show", "origin/main:data/arome/forecast.json"],
                            check=True, text=True, capture_output=True)
    manifest = json.loads(result.stdout)
    run_id = str(manifest["run_time"]).replace("-", "").replace(":", "").replace("Z", "Z")
    current_tag = TAG_PREFIX + run_id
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
