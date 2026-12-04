#!/usr/bin/env python3
"""Lightweight watcher for contiguous, per-lead AROME availability."""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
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
COMPLETE_MANIFEST = Path("data/arome/forecast-complete.json")
STAGING_DIR = Path("data/arome/staging")
USER_AGENT = "SardegnaMeteoLive/1.0 availability-check"
SOURCE_STATS = {"http_200": 0, "http_404": 0, "http_error": 0, "transient_error": 0, "sizes": []}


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
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                size = int(response.headers.get("Content-Length", "0"))
                if response.status != 200:
                    SOURCE_STATS["http_error"] += 1
                    print(f"AROME fonte: HTTP {response.status} bytes={size} {url}", flush=True)
                    return False, response.headers.get("Last-Modified")
                SOURCE_STATS["http_200"] += 1
                SOURCE_STATS["sizes"].append(size)
                valid_size = (8_000_000 < size < 65_000_000) if check_size else (size == 0 or 100_000 < size < 65_000_000)
                if not valid_size:
                    print(f"AROME fonte: HTTP 200 dimensione GRIB2 non valida bytes={size} {url}", flush=True)
                return valid_size, response.headers.get("Last-Modified")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                SOURCE_STATS["http_404"] += 1
                print(f"AROME fonte: GRIB2 assente HTTP 404 {url}", flush=True)
                return False, None
            if exc.code in {408, 425, 429, 500, 502, 503, 504} and attempt < 2:
                time.sleep(0.5 * (2 ** attempt))
                continue
            SOURCE_STATS["http_error"] += 1
            print(f"AROME fonte: errore HTTP {exc.code} dopo {attempt + 1} tentativi {url}", flush=True)
            return False, None
        except (TimeoutError, urllib.error.URLError, OSError, ValueError) as exc:
            if attempt < 2:
                time.sleep(0.5 * (2 ** attempt))
                continue
            SOURCE_STATS["transient_error"] += 1
            print(f"AROME fonte: errore temporaneo {type(exc).__name__} dopo 3 tentativi {url}", flush=True)
            return False, None
    return False, None

def available_leads(candidate: dt.datetime, probe: Callable[[str, bool], tuple[bool, str | None]],
                    start: int = 1, maximum: int = 51) -> tuple[list[int], list[str | None]]:
    """Return only the contiguous lead prefix present in all required GRIB packs.

    A missing lead stops the prefix: a later available file is never treated as
    proof that intermediate SP1/SP2/SP3 files exist.
    """
    leads: list[int] = []
    last_modified: list[str | None] = []
    # The three source packs for a lead are independent. Probe them together to
    # reduce the scan time while preserving strict contiguous-prefix semantics.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for lead in range(start, maximum + 1):
            packs = ("SP1", "SP2", "SP3")
            futures = [
                pool.submit(probe, url_for(candidate, lead, pack), pack == "SP2")
                for pack in packs
            ]
            results = [future.result() for future in futures]
            last_modified.extend(modified for _, modified in results)
            failed = next((index for index, (ready, _) in enumerate(results) if not ready), None)
            if failed is not None:
                pack = packs[failed]
                print(f"AROME non pronto: run={iso(candidate)} pack={pack} H+{lead:02d}", flush=True)
                break
            leads.append(lead)
    return leads, last_modified


def cycle_ready(candidate: dt.datetime, probe: Callable[[str, bool], tuple[bool, str | None]]) -> tuple[bool, list[str | None]]:
    """Legacy compatibility wrapper: readiness means at least H+1 is complete."""
    leads, modified = available_leads(candidate, probe, maximum=1)
    return bool(leads), modified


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
    latest_failed: dt.datetime | None = None
    latest_success: dt.datetime | None = None
    current_run_id = os.environ.get("GITHUB_RUN_ID", "")
    for run in runs.get("workflow_runs", []):
        # The updater may run this watcher after publication to enqueue the
        # next incremental batch. Do not treat that same updater run as a
        # competing active run.
        if current_run_id and str(run.get("id", "")) == current_run_id:
            continue
        if run.get("status") in {"queued", "in_progress", "waiting", "requested"}:
            active = True
            continue
        if run.get("status") != "completed":
            continue
        stamp_value = run.get("updated_at") or run.get("created_at")
        if not stamp_value:
            continue
        stamp = dt.datetime.fromisoformat(str(stamp_value).replace("Z", "+00:00"))
        if run.get("conclusion") in {"failure", "timed_out"}:
            latest_failed = max(latest_failed or stamp, stamp)
        elif run.get("conclusion") == "success":
            latest_success = max(latest_success or stamp, stamp)
    # A failed attempt is retried only when it is still the newest outcome.
    # Older failures from fixed code must not block a healthy pipeline for 30 min.
    recent_failed = bool(
        latest_failed
        and (latest_success is None or latest_failed > latest_success)
        and now - latest_failed < dt.timedelta(minutes=10)
    )
    return active, recent_failed


def dispatch(token: str, candidate: dt.datetime, available_through: int | None = None) -> None:
    url = f"https://api.github.com/repos/{OWNER_REPO}/actions/workflows/{UPDATE_WORKFLOW}/dispatches"
    inputs = {"run_time": iso(candidate)}
    if available_through is not None:
        inputs["available_through"] = str(available_through)
    body = json.dumps({"ref": "main", "inputs": inputs}).encode()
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
             trigger: Callable[[dt.datetime, int], None], published_leads: list[int] | None = None,
             published_complete: bool = True, staging_run: dt.datetime | None = None,
              staging_leads: list[int] | None = None,
              staging_progress: dict[dt.datetime, list[int]] | None = None) -> dt.datetime | None:
    """Find the newest complete source cycle before spending work on partials.

    published_run is always the last atomically published complete cycle. The
    incremental forecast.json/staging run is deliberately not a lower bound:
    it may be newer while an intermediate cycle is already complete at source.
    """
    if active:
        print("AROME check: elaborazione full già in coda o in corso", flush=True)
        return None
    if recent_failed:
        print("AROME check: nuovo tentativo differito dopo errore recente", flush=True)
        return None

    observed: list[tuple[dt.datetime, list[int]]] = []
    for candidate in candidates(now, published_run):
        stats_before = {key: (len(value) if key == "sizes" else value)
                        for key, value in SOURCE_STATS.items()}
        started = time.monotonic()
        leads, modified = available_leads(candidate, probe, start=1, maximum=51)
        elapsed = time.monotonic() - started
        through = leads[-1] if leads else 0
        sizes = SOURCE_STATS["sizes"][stats_before["sizes"]:]
        ok_delta = SOURCE_STATS["http_200"] - stats_before["http_200"]
        missing_delta = SOURCE_STATS["http_404"] - stats_before["http_404"]
        error_delta = (SOURCE_STATS["http_error"] - stats_before["http_error"]
                       + SOURCE_STATS["transient_error"] - stats_before["transient_error"])
        size_range = f"{min(sizes)}-{max(sizes)}" if sizes else "n/d"
        print(f"AROME check: run={iso(candidate)} source_through=H+{through:02d} "
              f"complete={through == 51} probe_seconds={elapsed:.2f} "
              f"HTTP200={ok_delta} HTTP404={missing_delta} errors={error_delta} "
              f"GRIB2_bytes={size_range} last_modified_headers={sum(v is not None for v in modified)}/{len(modified)}",
              flush=True)
        if through == 51:
            # Candidates are newest-first. The first cycle with every source
            # package through H+51 is therefore the newest complete run; older
            # candidates cannot improve the user-visible forecast.
            print(f"AROME check: priorità alla corsa completa più recente {iso(candidate)}", flush=True)
            trigger(candidate, through)
            print(f"AROME check: workflow avviato per {iso(candidate)} fino a H+{through:02d}", flush=True)
            return candidate
        observed.append((candidate, leads))

    partial = [(candidate, leads) for candidate, leads in observed if leads]
    if not partial:
        print(f"AROME check: nessuna nuova scadenza; completa pubblicata={iso(published_run)}", flush=True)
        return None
    # Without a complete candidate, finish the source cycle closest to H+51.
    # On equal progress keep the currently staged run, then prefer newest.
    selected, leads = max(
        partial,
        key=lambda item: (
            len(item[1]),
            item[0] == staging_run if staging_run is not None else False,
            item[0],
        ),
    )
    already_staged = (staging_progress or {}).get(selected, [])
    if not already_staged and selected == staging_run:
        already_staged = staging_leads or []
    if already_staged and leads[-1] <= max(already_staged):
        print(f"AROME check: staging {iso(selected)} già acquisito fino a H+{max(already_staged):02d}; "
              f"nessuna nuova scadenza alla fonte", flush=True)
        return None
    print(f"AROME check: nessuna corsa completa alla fonte; continuo {iso(selected)} "
          f"da H+{leads[-1]:02d}", flush=True)
    trigger(selected, leads[-1])
    print(f"AROME check: workflow avviato per {iso(selected)} fino a H+{leads[-1]:02d}", flush=True)
    return selected

def main() -> None:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("GITHUB_TOKEN mancante")
    complete_manifest = json.loads(COMPLETE_MANIFEST.read_text(encoding="utf-8"))
    published_run = dt.datetime.fromisoformat(str(complete_manifest["run_time"]).replace("Z", "+00:00"))
    staging_run = None
    staging_leads: list[int] = []
    if MANIFEST.exists():
        staging_manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        staging_run = dt.datetime.fromisoformat(str(staging_manifest["run_time"]).replace("Z", "+00:00"))
        staging_leads = [int(value) for value in staging_manifest.get("available_leads", [])]
    staging_progress: dict[dt.datetime, list[int]] = {}
    if STAGING_DIR.exists():
        for path in STAGING_DIR.glob("*.json"):
            try:
                staged = json.loads(path.read_text(encoding="utf-8"))
                staged_run = dt.datetime.fromisoformat(str(staged["run_time"]).replace("Z", "+00:00"))
                staging_progress[staged_run] = [
                    int(value) for value in staged.get("available_leads", [])
                ]
            except (OSError, ValueError, KeyError, TypeError):
                print(f"AROME staging ignorato: metadati non validi {path}", flush=True)
    active, recent_failed = workflow_state(token)
    run_once(dt.datetime.now(dt.timezone.utc), published_run, head_ok, active, recent_failed,
             lambda candidate, through: dispatch(token, candidate, through),
             published_complete=True, staging_run=staging_run, staging_leads=staging_leads,
             staging_progress=staging_progress)


if __name__ == "__main__":
    main()
