#!/usr/bin/env python3
"""Lightweight 10-minute AROME availability watcher.

This watcher never downloads or processes GRIB files. It dispatches the full
collector only when a newer cycle passes the same SP1/SP2/SP3 readiness checks
as the collector. The expensive workflow remains serialized and keeps the last
published forecast until it commits a complete replacement.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

BASE = "https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net"
OWNER_REPO = "matteotidili/sardegna-meteolive-data"
UPDATE_WORKFLOW = "update-arome-hd.yml"
MANIFEST = Path("data/arome/forecast.json")
USER_AGENT = "SardegnaMeteoLive/1.0 availability-check"


def iso(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def url_for(run: dt.datetime, lead: int, pack: str) -> str:
    stamp = iso(run)
    return (f"{BASE}/pnt/{stamp}/arome/001/{pack}/"
            f"arome__001__{pack}__{lead:02d}H__{stamp}.grib2")


def candidates(now: dt.datetime, published_run: dt.datetime):
    now = now.astimezone(dt.timezone.utc)
    published_run = published_run.astimezone(dt.timezone.utc)
    start = now.replace(hour=(now.hour // 3) * 3, minute=0, second=0, microsecond=0)
    for offset in range(9):
        candidate = start - dt.timedelta(hours=3 * offset)
        if candidate <= published_run:
            break
        yield candidate


def head_ok(url: str, check_size: bool) -> tuple[bool, str | None]:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            size = int(response.headers.get("Content-Length", "0"))
            if response.status != 200:
                return False, response.headers.get("Last-Modified")
            valid_size = (8_000_000 < size < 65_000_000) if check_size else (size == 0 or 100_000 < size < 65_000_000)
            return valid_size, response.headers.get("Last-Modified")
    except (urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        return False, None


def cycle_ready(candidate: dt.datetime, probe: Callable[[str, bool], tuple[bool, str | None]]) -> tuple[bool, list[str | None]]:
    # Keep this set in sync with update_arome_hd.py::cycle_ready. H+51 is
    # required by today's full-run collector, so this dispatch avoids failed
    # heavy jobs while still checking for readiness every ten minutes.
    probes = [
        ("SP2", 1, True), ("SP2", 31, True), ("SP2", 51, True),
        ("SP1", 1, False), ("SP1", 31, False), ("SP1", 51, False),
        ("SP3", 1, False), ("SP3", 31, False), ("SP3", 51, False),
    ]
    last_modified: list[str | None] = []
    for pack, lead, check_size in probes:
        ready, modified = probe(url_for(candidate, lead, pack), check_size)
        last_modified.append(modified)
        if not ready:
            print(f"AROME non pronto: run={iso(candidate)} pack={pack} H+{lead:02d}", flush=True)
            return False, last_modified
    return True, last_modified


def workflow_state(token: str) -> tuple[bool, bool]:
    """Return (active run exists, recent failed attempt exists)."""
    url = f"https://api.github.com/repos/{OWNER_REPO}/actions/workflows/{UPDATE_WORKFLOW}/runs?per_page=20"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(request, timeout=15) as response:
        runs = json.loads(response.read())
    now = dt.datetime.now(dt.timezone.utc)
    active = False
    recent_failed = False
    for run in runs.get("workflow_runs", []):
        if run.get("status") in {"queued", "in_progress", "waiting", "requested"}:
            active = True
        if run.get("status") == "completed" and run.get("conclusion") in {"failure", "timed_out"}:
            created = dt.datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            if now - created < dt.timedelta(minutes=30):
                recent_failed = True
    return active, recent_failed


def dispatch(token: str, candidate: dt.datetime) -> None:
    url = f"https://api.github.com/repos/{OWNER_REPO}/actions/workflows/{UPDATE_WORKFLOW}/dispatches"
    body = json.dumps({"ref": "main", "inputs": {"run_time": iso(candidate)}}).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 204:
            raise RuntimeError(f"GitHub workflow_dispatch inatteso: HTTP {response.status}")


def run_once(now: dt.datetime, published_run: dt.datetime,
             probe: Callable[[str, bool], tuple[bool, str | None]],
             active: bool, recent_failed: bool,
             trigger: Callable[[dt.datetime], None]) -> dt.datetime | None:
    if active:
        print("AROME check: elaborazione full già in coda o in corso", flush=True)
        return None
    if recent_failed:
        print("AROME check: nuovo tentativo differito dopo errore recente", flush=True)
        return None
    for candidate in candidates(now, published_run):
        started = time.monotonic()
        ready, modified = cycle_ready(candidate, probe)
        elapsed = time.monotonic() - started
        print(f"AROME check: run={iso(candidate)} ready={str(ready).lower()} "
              f"probe_seconds={elapsed:.2f} last_modified_headers={sum(v is not None for v in modified)}/9",
              flush=True)
        if ready:
            trigger(candidate)
            print(f"AROME check: workflow avviato per {iso(candidate)}", flush=True)
            return candidate
    print(f"AROME check: nessuna nuova corsa completa; pubblicata={iso(published_run)}", flush=True)
    return None


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("GITHUB_TOKEN mancante")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    published_run = dt.datetime.fromisoformat(str(manifest["run_time"]).replace("Z", "+00:00"))
    active, recent_failed = workflow_state(token)
    run_once(dt.datetime.now(dt.timezone.utc), published_run, head_ok, active, recent_failed,
             lambda candidate: dispatch(token, candidate))


if __name__ == "__main__":
    main()
