"""Acquire verified precipitation observations from Sardegna CEDOC."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
from email.utils import parsedate_to_datetime
import json
import math
import os
from pathlib import Path
import random
import re
from threading import Lock, local
import time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BASE = "https://www.sardegnacedoc.it/idrografico"
BULK = "/webgis/ajax/pluviometria"
OUT = Path("data/cedoc.json")
LAST_VALID = Path("data/cedoc_last_valid.json")
SITES = Path("data/cedoc_sites.json")
CATALOG = Path("data/cedoc_sensors.json")
TZ = ZoneInfo("Europe/Rome")
UTC = dt.timezone.utc
REFRESH_MINUTES = 15
FRESH = dt.timedelta(minutes=90)
STALE = dt.timedelta(hours=3)
FUTURE_TOLERANCE = dt.timedelta(minutes=6)
SOURCE = "Sardegna CEDOC / ADIS – Regione Autonoma della Sardegna"
CALENDAR_DAYS = {"rain_today": 1}
ROLLING_HOURS = {"rain_3d": 72, "rain_4d": 96}
VARIABLES = ("rain_48h", "rain_today", *ROLLING_HOURS)
READ_STATES = {"ok", "partial", "unreachable", "unavailable", "invalid"}
SENSOR_RE = re.compile(r"/(?:idrografico/)?sensore/(\d+)/(\d+)/(20207|20406)(?!\d)")
STATION_RE = re.compile(r"/idrografico/stazione/(\d+)/?$")
STAMP_RE = r"(\d{1,2}[-/]\d{1,2}[-/]\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?)"
NUMBER_RE = r"([+-]?\d+(?:[.,]\d+)?)"
ROLLING_RE = re.compile(
    STAMP_RE + r"\s*[:–]?\s*" + NUMBER_RE + r"\s*mm\s*(?:nelle\s+)?ultime\s+48\s*(?:h|ore)\b", re.I
)


def utcnow():
    return dt.datetime.now(UTC)


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def parse_iso(value):
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except (AttributeError, ValueError):
        return None


def parse_time(value, fetched_at):
    day, clock = value.split()
    naive = dt.datetime.strptime(day.replace("/", "-") + " " + clock,
                                 "%d-%m-%Y %H:%M:%S" if clock.count(":") == 2 else "%d-%m-%Y %H:%M")
    possible = {naive.replace(tzinfo=TZ, fold=fold).astimezone(UTC) for fold in (0, 1)}
    possible = [candidate for candidate in possible if candidate <= fetched_at + FUTURE_TOLERANCE
                and candidate.astimezone(TZ).replace(tzinfo=None) == naive]
    if len(possible) != 1:
        raise ValueError("Orario CEDOC ambiguo, inesistente o nel futuro")
    return possible[0]


def number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = float(str(value).replace(",", "."))
    except (ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) and low <= parsed <= high else None


def coordinates(lat, lon):
    return number(lat, 38.6, 41.5), number(lon, 7.5, 10.4)


def data_file(path):
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("stations"), list):
        raise ValueError(f"Dataset CEDOC non valido: {path}")
    return payload


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n",
                       encoding="utf-8")
    pending.replace(path)


def retry_after(value):
    try:
        return max(0, float(value))
    except (TypeError, ValueError):
        try:
            return max(0, (parsedate_to_datetime(value) - utcnow()).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 0


class Client:
    """Share request spacing and rate-limit pauses across the worker pool."""

    def __init__(self):
        self.workers = max(1, min(8, int(os.getenv("CEDOC_WORKERS", "4"))))
        self.interval = max(0.25, float(os.getenv("CEDOC_REQUEST_INTERVAL", "0.75")))
        self.timeout = max(2, float(os.getenv("CEDOC_TIMEOUT", "12")))
        self.attempts = max(1, min(4, int(os.getenv("CEDOC_ATTEMPTS", "2"))))
        self.sessions = local()
        self.lock = Lock()
        self.next_request = 0.0
        self.deadline = time.monotonic() + max(10, int(os.getenv("CEDOC_BUDGET_SECONDS", "800")))

    def wait_for_slot(self):
        while True:
            with self.lock:
                now = time.monotonic()
                if max(now, self.next_request) >= self.deadline:
                    raise requests.Timeout("Tempo disponibile per la scansione CEDOC esaurito")
                delay = self.next_request - now
                if delay <= 0:
                    self.next_request = now + self.interval
                    return
            time.sleep(delay)

    def get(self, path, *, json_response=False):
        if not hasattr(self.sessions, "session"):
            self.sessions.session = requests.Session()
        for attempt in range(self.attempts):
            self.wait_for_slot()
            delay = 2 ** attempt + random.uniform(0, 0.75)
            try:
                response = self.sessions.session.get(
                    BASE + path, timeout=(min(6, self.timeout), self.timeout),
                    headers={"User-Agent": "SardegnaMeteoLive/1.0 (public rain-data monitor)",
                             "Accept": "application/json,*/*" if json_response else "text/html,*/*",
                             "Cache-Control": "no-cache", "Pragma": "no-cache"},
                )
                if response.status_code == 429 or response.headers.get("Retry-After"):
                    pause = max(delay, retry_after(response.headers.get("Retry-After")))
                    with self.lock:
                        self.next_request = max(self.next_request, time.monotonic() + pause)
                response.raise_for_status()
                if not response.content.strip():
                    raise ValueError("Risposta CEDOC vuota")
                if json_response:
                    return response.json(), utcnow()
                return BeautifulSoup(response.content, "html.parser"), utcnow()
            except requests.HTTPError as exc:
                if exc.response.status_code not in {408, 425, 429, 500, 502, 503, 504} or attempt + 1 == self.attempts:
                    raise
            except (requests.ConnectionError, requests.Timeout, ValueError):
                if attempt + 1 == self.attempts:
                    raise
            time.sleep(delay)


def sensor_path(path):
    match = SENSOR_RE.fullmatch(path) if isinstance(path, str) else None
    return match.groups() if match else None


def station_code(value):
    text = str(value)
    return text if re.fullmatch(r"\d+", text) else None


def bulk_sites(payload):
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
        raise ValueError("GeoJSON CEDOC non valido")
    sites = {}
    for feature in payload["features"]:
        if not isinstance(feature, dict):
            continue
        props, geo = feature.get("properties"), feature.get("geometry")
        if not isinstance(props, dict) or not isinstance(geo, dict) or geo.get("type") != "Point":
            continue
        code = station_code(props.get("StatNum"))
        coords = geo.get("coordinates")
        if not code or not isinstance(coords, list) or len(coords) < 2:
            continue
        lat, lon = coordinates(coords[1], coords[0])
        url = props.get("url")
        url_match = STATION_RE.fullmatch(urlsplit(url).path) if isinstance(url, str) else None
        if lat is None or lon is None or not url_match or url_match.group(1) != code:
            continue
        name = props.get("StatName") or props.get("Municipality") or code
        entry = {"station_id": code, "name": str(name).strip(), "lat": lat, "lon": lon,
                 "source_url": BASE + "/stazione/" + code}
        # The map may contain several values for the same StatNum and no per-feature
        # timestamp. Use only its geographic metadata; never pick a rain value here.
        sites.setdefault(code, entry)
    if not sites:
        raise ValueError("GeoJSON CEDOC senza stazioni verificabili")
    return sites


def table_fields(soup):
    fields = {}
    table = soup.find("table")
    if table:
        for row in table.find_all("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            for label, value in zip(cells[::2], cells[1::2]):
                key = re.sub(r"[^a-z0-9]", "", label.get_text(" ", strip=True).lower())
                fields[key] = value.get_text(" ", strip=True)
    return fields


def read_station(soup, code, fetched_at):
    fields = table_fields(soup)
    heading = soup.find("h2")
    if fields.get("codicestazione", fields.get("codicestatione")) != code or not heading:
        raise ValueError("Scheda stazione CEDOC mancante o con codice inatteso")
    lat, lon = coordinates(fields.get("latitudinewgs84"), fields.get("longitudinewgs84"))
    site = {"station_id": code, "name": heading.get_text(" ", strip=True), "lat": lat, "lon": lon,
            "source_url": BASE + "/stazione/" + code}
    links = sorted({"/sensore/" + "/".join(match.groups()) for match in SENSOR_RE.finditer(str(soup).replace("\\/", "/"))
                    if match.group(1) == code})
    text = soup.get_text(" ", strip=True)
    section = re.split(r"Rilevamento\s+(?:delle\s+)?precipitazioni\s*:?", text, flags=re.I, maxsplit=1)
    match = ROLLING_RE.search(section[1][:220]) if len(section) == 2 else None
    if not match:
        return site, links, None
    value = number(match.group(2), 0, 1800)
    if value is None:
        return site, links, None
    try:
        observed = parse_time(match.group(1), fetched_at)
    except ValueError:
        return site, links, None
    return site, links, measure(value, observed, fetched_at, site["source_url"])


def read_aggregates(soup, code, sensor):
    fields = table_fields(soup)
    if (fields.get("codicestazione", fields.get("codicestatione")) != code
            or fields.get("codicesensore") != sensor
            or not re.fullmatch(r"pluviometro|pioggia\s+cumulata", fields.get("tipo", ""), re.I)):
        raise ValueError("Scheda pluviometro CEDOC mancante o con codice inatteso")
    labels = {
        "giornaliere": {"rain_today": r"Pioggia\s+cumulata\s+oggi"},
        "aggregate": {"rain_3d": r"Pioggia\s+cumulata\s+in\s+tre\s+giorni",
                      "rain_4d": r"Pioggia\s+cumulata\s+in\s+quattro\s+giorni"},
    }
    values = {}
    for section, patterns in labels.items():
        heading = soup.find(re.compile(r"^h[2-5]$"), string=re.compile(
            rf"^Precipitazioni\s+cumulate\s+{section}$", re.I))
        if not heading:
            continue
        for sibling in heading.next_siblings:
            tag = getattr(sibling, "name", None)
            if tag in {"h2", "h3", "h4", "h5"}:
                break
            if tag:
                rows = sibling.find_all("tr") or [sibling]
                for row in rows:
                    for key, label in patterns.items():
                        match = re.fullmatch(label + r"\s*:?\s*" + NUMBER_RE + r"\s*mm",
                                             row.get_text(" ", strip=True), re.I)
                        if match:
                            value = number(match.group(1), 0, 1800)
                            if value is None or key in values and values[key] != value:
                                raise ValueError(f"Aggregato CEDOC non valido o duplicato: {key}")
                            values[key] = value
    # These are nested calendar windows from the same sensor page.
    for smaller, larger in (("rain_today", "rain_3d"), ("rain_3d", "rain_4d")):
        if smaller in values and larger in values and values[smaller] > values[larger] + 0.01:
            raise ValueError(f"Aggregati CEDOC incoerenti: {smaller}, {larger}")
    return values


def read_daily(soup, code, sensor):
    return read_aggregates(soup, code, sensor).get("rain_today")


def read_sensor_time(soup, code, sensor, fetched):
    """Read the latest timestamp from this sensor's continuous series."""
    fields = table_fields(soup)
    if fields.get("codicestazione", fields.get("codicestatione")) != code or fields.get("codicesensore") != sensor:
        raise ValueError("Serie CEDOC di un sensore differente")
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        header = [cell.get_text(" ", strip=True).lower() for cell in rows[0].find_all(["th", "td"])]
        if header != ["data/ora", "valore (mm)"]:
            continue
        cells = rows[1].find_all(["th", "td"])
        if len(cells) != 2 or not re.fullmatch(STAMP_RE, cells[0].get_text(" ", strip=True)):
            break
        return parse_time(cells[0].get_text(" ", strip=True), fetched)
    raise ValueError("Orario della serie CEDOC non disponibile")


def calendar_metadata(variable, observed):
    days = CALENDAR_DAYS[variable]
    day = observed.astimezone(TZ).date()
    start = dt.datetime.combine(day - dt.timedelta(days=days - 1), dt.time.min, TZ)
    return {"local_day": day.isoformat(), "window_kind": "calendar_days",
            "calendar_days": days, "period_start": stamp(start.astimezone(UTC))}


def rolling_metadata(variable, observed):
    hours = ROLLING_HOURS[variable]
    return {"window_kind": "rolling_hours", "window_hours": hours,
            "period_start": stamp(observed - dt.timedelta(hours=hours))}


def counter_windows(soup, code, sensor, fetched, reference=None, *, audit=None):
    """Difference the source cumulative series at exact elapsed-hour boundaries."""
    fields = table_fields(soup)
    if fields.get("codicestazione", fields.get("codicestatione")) != code or fields.get("codicesensore") != sensor:
        raise ValueError("Serie CEDOC di un sensore differente")
    marker = "var plot = $.jqplot('chart',[["
    scripts = [script.get_text() for script in soup.find_all("script") if marker in script.get_text()]
    if len(scripts) != 1:
        raise ValueError("Serie cumulata continua CEDOC assente o ambigua")
    try:
        raw = scripts[0].split(marker, 1)[1].split("]],{", 1)[0]
        points = json.loads("[" + raw + "]")
        end_local = dt.datetime.fromisoformat(points[-1][0])
        latest = parse_time(end_local.strftime("%d-%m-%Y %H:%M"), fetched)
        observed = parse_iso(reference["observed_at"]) if reference else latest
        if not observed or observed > latest or observed.second or observed.microsecond:
            raise ValueError("Riferimento temporale della serie CEDOC incoerente")
        end = observed.astimezone(TZ)
        end_key = end.strftime("%Y-%m-%d %H:%M")
        end_index = next(i for i, point in enumerate(points) if point[0] == end_key)
        total = number(points[end_index][1], 0, 10000)
        if total is None:
            raise ValueError("Ultima lettura CEDOC non valida")

        # CEDOC plots a cumulative counter, not a series of per-minute amounts.
        # Missing interior timestamps do not remove rainfall from the difference.
        # Walk backwards: a reset or invalid point only affects older boundaries.
        boundaries = {hours: (observed - dt.timedelta(hours=hours)).astimezone(TZ)
                      for hours in (48, *ROLLING_HOURS.values())}
        pending = {start.replace(tzinfo=None): hours for hours, start in boundaries.items()
                   if start.utcoffset() == end.utcoffset()}
        differences = {}
        if audit is not None:
            audit.update(end=stamp(observed), counter=total, starts={})
        later, high = end.replace(tzinfo=None), total
        for label, amount in reversed(points[:end_index]):
            when = dt.datetime.fromisoformat(label)
            value = number(amount, 0, 10000)
            if value is None or when >= later or value > high + 1e-6:
                break
            for boundary in tuple(pending):
                if when > boundary:
                    continue
                hours = pending.pop(boundary)
                # A gap spanning a cutoff is determinate only on a plateau
                # bracketed by two actual readings. Never extrapolate or fill.
                if when != boundary and abs(high - value) > 1e-6:
                    continue
                result = round(total - value, 2)
                if number(result, 0, 1800) is not None:
                    differences[hours] = result
                    if audit is not None:
                        audit["starts"][hours] = {"at": stamp(boundaries[hours]), "counter": value,
                                                  "plateau": when != boundary}
            if not pending:
                break
            later, high = when, value
        return observed, differences
    except (IndexError, KeyError, TypeError, StopIteration, json.JSONDecodeError) as exc:
        raise ValueError("Serie cumulata CEDOC non valida o incompleta") from exc


def verified_windows(soup, code, sensor, fetched, expected=None, *, multiple=False):
    # The station summary provides a common reference instant, even for
    # multiple gauges. Its amount belongs to just one of those gauges.
    audit = {} if os.getenv("GITHUB_ACTIONS") == "true" else None
    observed, differences = counter_windows(soup, code, sensor, fetched, expected, audit=audit)
    if expected and not multiple and (48 not in differences or abs(differences[48] - expected["value"]) > 0.051):
        raise ValueError("La serie continua non riproduce il cumulato CEDOC a 48 ore")
    amounts = {key: differences[hours] for key, hours in ROLLING_HOURS.items() if hours in differences}
    if not amounts:
        raise ValueError("Nessuna finestra CEDOC verificabile")
    if audit is not None:
        # Keep the original boundary readings in the job log for independent
        # verification without downloading the series again or growing the feed.
        print("CEDOC_COUNTER " + json.dumps(dict(audit, station=code, sensor=sensor,
              station_48h=expected["value"] if expected else None), separators=(",", ":")), flush=True)
    return observed, amounts, differences.get(48)


def read_continuous(soup, code, sensor, fetched, expected=None):
    observed, amounts, _ = verified_windows(soup, code, sensor, fetched, expected)
    return observed, amounts


def measure(value, observed, fetched, source_url, **extra):
    return {"value": value, "unit": "mm", "observed_at": stamp(observed),
            "fetched_at": stamp(fetched) if fetched else None, "source_url": source_url, **extra}


def key_for(station_id, sensor_id):
    return str(station_id), str(sensor_id) if sensor_id is not None else None


def saved_measurements(payloads, known_sensors, checked):
    result = {}
    for payload in payloads:
        for row in payload.get("stations", []):
            code = station_code(row.get("station_id"))
            if not code:
                continue
            path = sensor_path(urlsplit(row.get("source_url") or "").path.removeprefix("/idrografico"))
            sensor = station_code(row.get("sensor_id")) or (path[1] if path and path[0] == code else None)
            if sensor is None and len(known_sensors.get(code, [])) == 1:
                sensor = known_sensors[code][0]
            key = key_for(code, sensor)
            for variable in VARIABLES:
                observed = parse_iso(row.get("last"))
                saved = row.get("variables")
                original_path = BASE + "/stazione/" + code if variable == "rain_48h" else row.get("source_url")
                current = (saved.get(variable) or {}) if isinstance(saved, dict) else {
                    "value": row.get(variable), "observed_at": row.get("last"), "source_url": original_path,
                    "local_day": row.get("observed_day") or (observed.astimezone(TZ).date().isoformat() if observed else None),
                }
                value = number(current.get("value"), 0, 1800)
                observed = parse_iso(current.get("observed_at"))
                source_url = current.get("source_url")
                if (value is None or not observed or observed > checked + FUTURE_TOLERANCE
                        or not isinstance(source_url, str) or not source_url.startswith(BASE + "/")):
                    continue
                if variable in ROLLING_HOURS and (
                        current.get("window_kind") != "rolling_hours"
                        or current.get("window_hours") != ROLLING_HOURS[variable]):
                    continue
                extra = (rolling_metadata(variable, observed) if variable in ROLLING_HOURS
                         else {"local_day": observed.astimezone(TZ).date().isoformat()} if variable == "rain_today" else {})
                if variable in ROLLING_HOURS and current.get("matches_station_48h") is True:
                    extra["matches_station_48h"] = True
                if current.get("observed_at_basis"):
                    extra["observed_at_basis"] = current["observed_at_basis"]
                prior = result.setdefault(key, {}).get(variable)
                if not prior or observed >= parse_iso(prior["observed_at"]):
                    result[key][variable] = measure(value, observed, parse_iso(current.get("fetched_at")), source_url, **extra)
    return result


def read_network(client, seeds, previous):
    """Read published station totals and the source's continuous gauge series."""
    def read(code):
        paths = set(seeds[code])
        try:
            page, fetched = client.get("/stazione/" + code)
            site, discovered, rolling = read_station(page, code, fetched)
            paths.update(discovered)
        except requests.RequestException as exc:
            error = f"HTTP {exc.response.status_code}" if exc.response is not None else type(exc).__name__
            return code, None, paths, {}, {}, "unreachable", error
        except ValueError as exc:
            return code, None, paths, {}, {}, "invalid", str(exc)
        daily, daily_states = {}, {}
        if paths:
            for path in sorted(paths):
                _, sensor, kind = sensor_path(path)
                values = {}
                observed = parse_iso(rolling["observed_at"]) if rolling and len(paths) == 1 else None
                old = previous.get((code, sensor), {})
                if (observed and "rain_48h" in old and old["rain_48h"]["value"] == rolling["value"]
                        and all(key in old and old[key]["observed_at"] == stamp(observed)
                                for key in ("rain_today", *ROLLING_HOURS))):
                    daily[sensor] = {key: old[key] for key in ("rain_today", *ROLLING_HOURS)}
                    continue
                series_path = f"/elaborazioni/{code}/{sensor}/{kind}"
                try:
                    series, series_fetched = client.get(series_path)
                    observed, amounts, check48 = verified_windows(
                        series, code, sensor, series_fetched, rolling, multiple=len(paths) > 1)
                    matches = (rolling and check48 is not None and rolling["observed_at"] == stamp(observed)
                               and abs(check48 - rolling["value"]) <= 0.051)
                    if len(amounts) != len(ROLLING_HOURS):
                        daily_states[sensor] = "partial"
                    for key, amount in amounts.items():
                        values[key] = measure(amount, observed, series_fetched, BASE + series_path,
                                              **rolling_metadata(key, observed),
                                              **({"matches_station_48h": True} if matches and len(paths) > 1 else {}),
                                              observed_at_basis="sensor_continuous_series")
                except requests.RequestException:
                    daily_states[sensor] = "unreachable"
                except ValueError:
                    daily_states[sensor] = "invalid"
                if observed and observed.astimezone(TZ).date() == fetched.astimezone(TZ).date():
                    try:
                        sensor_page, daily_fetched = client.get(path)
                        amount = read_daily(sensor_page, code, sensor)
                        if amount is not None and daily_fetched.astimezone(TZ).date() == observed.astimezone(TZ).date():
                            values["rain_today"] = measure(
                                amount, observed, daily_fetched, BASE + path,
                                local_day=observed.astimezone(TZ).date().isoformat(),
                                observed_at_basis="station_precipitation_report" if len(paths) == 1 else "sensor_continuous_series")
                    except requests.RequestException:
                        daily_states[sensor] = "unreachable"
                    except ValueError:
                        daily_states[sensor] = "invalid"
                if values:
                    daily[sensor] = values
                elif sensor not in daily_states:
                    daily_states[sensor] = "unavailable"
        return code, site, paths, daily, daily_states, "ok" if rolling or daily else "unavailable", rolling

    with ThreadPoolExecutor(max_workers=client.workers) as pool:
        results = list(pool.map(read, sorted(seeds)))
        # Brief source outages can outlast the HTTP client's immediate retries.
        # Retry affected stations once at the end, with the same rate limit and
        # scan deadline. Never replace a successful reading with a partial one.
        retry = [i for i, (_, _, _, _, states, outcome, _) in enumerate(results)
                 if outcome == "unreachable" or "unreachable" in states.values()]
        if 0 < len(retry) < len(results):
            for i, candidate in zip(retry, pool.map(read, [results[i][0] for i in retry])):
                _, _, _, first_values, _, first_state, first_total = results[i]
                _, _, _, next_values, _, next_state, next_total = candidate
                if next_state != "ok":
                    continue
                if first_state == "ok" and first_total and (
                        not next_total or next_total["observed_at"] < first_total["observed_at"]):
                    continue
                if all(next_values.get(sensor, {}).get(key, {}).get("observed_at", "") >= entry["observed_at"]
                       for sensor, values in first_values.items() for key, entry in values.items()):
                    results[i] = candidate
        return results


def freshness(observed, now, retained, variable):
    age = now - observed
    if age > STALE or variable in CALENDAR_DAYS and observed.astimezone(TZ).date() != now.astimezone(TZ).date():
        return "historic"
    return "stale" if retained or age > FRESH else "fresh"


def variables_with_status(values, now, failed_status="unavailable"):
    return {
        key: (
            {**values[key], "retained": bool(values[key].get("retained")),
             "status": freshness(parse_iso(values[key]["observed_at"]), now, values[key].get("retained"), key)}
            if key in values else {"value": None, "unit": "mm", "observed_at": None, "fetched_at": None,
                                   "source_url": None,
                                   "status": "invalid" if failed_status == "invalid" else "unavailable"}
        ) for key in VARIABLES
    }


def make_row(code, sensor, site, readings, reading_status, now, source_url, detail=None):
    variables = variables_with_status(readings, now, reading_status)
    stamps = [entry["observed_at"] for entry in variables.values() if entry["observed_at"]]
    fetched = [entry["fetched_at"] for entry in variables.values() if entry["fetched_at"]]
    daily = variables["rain_today"]
    return {**site, "station_id": code, "sensor_id": sensor, "source_url": source_url,
            "reading_status": reading_status, "reading_error": detail, "variables": variables,
            "observed_at": max(stamps, default=None), "fetched_at": max(fetched, default=None),
            # Compatibility with the static classic viewer and other feed consumers.
            "last": max(stamps, default=None), "rain_48h": variables["rain_48h"]["value"],
            "rain_48h_source": "cedoc_direct" if "rain_48h" in readings else None,
            "rain_today": daily["value"] if daily.get("local_day") == now.astimezone(TZ).date().isoformat() else None,
            "observed_day": daily.get("local_day"),
            **{key: variables[key]["value"] for key in ROLLING_HOURS}}


def validate(payload):
    rows = payload["stations"]
    observed, seen = [], set()
    for row in rows:
        code, sensor = key_for(row["station_id"], row["sensor_id"])
        if not station_code(code) or sensor is not None and not station_code(sensor) or (code, sensor) in seen:
            raise ValueError("Identificativo CEDOC non valido o duplicato")
        seen.add((code, sensor))
        lat, lon = coordinates(row.get("lat"), row.get("lon"))
        if ((lat is None or lon is None) and (row.get("lat") is not None or row.get("lon") is not None)
                or row["reading_status"] not in READ_STATES):
            raise ValueError(f"Coordinate o stato CEDOC non validi: {code}")
        for variable in VARIABLES:
            entry = row["variables"][variable]
            if entry["unit"] != "mm":
                raise ValueError(f"Unità CEDOC inattesa: {code}")
            if entry["value"] is None:
                if entry["observed_at"] is not None or entry["status"] not in {"invalid", "unavailable"}:
                    raise ValueError(f"Misura CEDOC mancante non coerente: {code}")
                continue
            when = parse_iso(entry["observed_at"])
            fetched = parse_iso(entry["fetched_at"])
            if (number(entry["value"], 0, 1800) is None or not when
                    or when > parse_iso(payload["generated_at"]) + FUTURE_TOLERANCE
                    or entry["fetched_at"] is not None and (not fetched or when > fetched + FUTURE_TOLERANCE)
                    or not entry["source_url"].startswith(BASE + "/")
                    or entry["status"] not in {"fresh", "stale", "historic"}
                    or variable in CALENDAR_DAYS and entry["local_day"] != when.astimezone(TZ).date().isoformat()
                    or variable in ROLLING_HOURS and any(
                        entry.get(key) != value for key, value in rolling_metadata(variable, when).items())):
                raise ValueError(f"Misura CEDOC non valida: {code}, {variable}")
            observed.append(entry["observed_at"])
    if any(row["last"] for row in rows) != bool(observed) or payload["station_count"] != len(rows):
        raise ValueError("Riepilogo CEDOC incoerente")
    if payload["source_time"] != max(observed, default=None) or payload["oldest_observation"] != min(observed, default=None):
        raise ValueError("Intervallo osservazioni CEDOC incoerente")
    return bool(observed)


def grouped_coverage(rows, *, sensor_only=False):
    groups = {}
    for row in rows:
        key = key_for(row["station_id"], row["sensor_id"]) if sensor_only else row["station_id"]
        if not sensor_only or row["sensor_id"] is not None:
            groups.setdefault(key, []).append(row)
    with_value = sum(any(row["last"] for row in group) for group in groups.values())
    fresh = sum(any(measurement["status"] == "fresh" for row in group for measurement in row["variables"].values())
                for group in groups.values())
    unreachable = sum(all(row["reading_status"] == "unreachable" or row["reading_error"] == "unreachable"
                          for row in group) for group in groups.values())
    return {"censused": len(groups), "with_value": with_value, "without_value": len(groups) - with_value,
            "fresh": fresh, "older": with_value - fresh, "unreachable": unreachable}


def rainfall_coverage(rows, now):
    """Count distinct stations for each map layer at publication time."""
    coverage = {}
    for key, hours in {"rain_48h": 48, **ROLLING_HOURS}.items():
        best = {}
        for row in rows:
            value = row["variables"][key]
            if value["value"] is None:
                continue
            code = row["station_id"]
            observed = parse_iso(value["observed_at"])
            # The web client excludes archived intervals that no longer overlap
            # the selected duration. Preserve them in the historical snapshot.
            if value["retained"] and now - observed >= dt.timedelta(hours=hours):
                continue
            rank = (observed, not value["retained"])
            if code not in best or rank > best[code]:
                best[code] = rank
        current = sum(is_current for _, is_current in best.values())
        coverage[key] = {"with_value": len(best), "verified": current, "retained": len(best) - current}
    return coverage


def payload_for(rows, now, **extra):
    observed = [entry["observed_at"] for row in rows for entry in row["variables"].values() if entry["observed_at"]]
    return {"schema_version": 4, "generated_at": stamp(now), "source": SOURCE,
            "source_url": BASE + "/temporeale", "refresh_minutes": REFRESH_MINUTES,
            "station_sweep_minutes": REFRESH_MINUTES, "local_day": now.astimezone(TZ).date().isoformat(),
            "stations": rows, "station_count": len(rows), "source_time": max(observed, default=None),
            "oldest_observation": min(observed, default=None), **extra}


def acquire(client):
    started = utcnow()
    catalog = data_file(CATALOG)
    live = data_file(OUT)
    snapshot = data_file(LAST_VALID)
    old_geo = data_file(SITES)
    sites = {str(row["station_id"]): row for row in old_geo.get("stations", []) if station_code(row.get("station_id"))}
    seeds = {code: set() for code in sites}
    for row in catalog.get("stations", []):
        path = row.get("sensor_path")
        match = sensor_path(path)
        if match and match[0] == str(row.get("station_id")):
            seeds.setdefault(match[0], set()).add(path)
    known_sensors = {code: sorted({sensor_path(path)[1] for path in paths}) for code, paths in seeds.items()}
    previous = saved_measurements([snapshot, live], known_sensors, started)
    for code, _ in previous:
        seeds.setdefault(code, set())
    bulk_error = None
    try:
        bulk, _ = client.get(BULK, json_response=True)
        geography = bulk_sites(bulk)
        for code, site in geography.items():
            seeds.setdefault(code, set())
            sites.setdefault(code, site)
    except (requests.RequestException, ValueError) as exc:
        bulk_error = f"GeoJSON CEDOC non disponibile ({type(exc).__name__})."
    if not seeds:
        raise RuntimeError("Nessuna anagrafica CEDOC utilizzabile")
    results = read_network(client, seeds, previous)
    now = utcnow()
    rows, snapshot_rows, catalog_rows = [], [], []
    updated_count = 0
    prior_sensors = {}
    for code, sensor in previous:
        prior_sensors.setdefault(code, set()).add(sensor)
    for code, site, paths, daily, daily_states, outcome, result in results:
        if site and site["name"] and site["lat"] is not None and site["lon"] is not None:
            sites[code] = site
        geography = sites.get(code, {"name": site["name"] if site else code, "lat": None, "lon": None})
        sensor_urls = {sensor_path(path)[1]: BASE + path for path in sorted(paths)}
        catalog_rows.extend({"station_id": code, "sensor_id": sensor, "name": geography["name"],
                             "sensor_path": url.removeprefix(BASE)} for sensor, url in sensor_urls.items())
        sensors = set(sensor_urls) | (prior_sensors.get(code, set()) - {None})
        station_url = BASE + "/stazione/" + code
        # Keep a separate station observation if a published 48 h total cannot be
        # attributed unambiguously to one of several sensors.
        if not sensors or len(sensors) > 1 and (result or None in prior_sensors.get(code, ())):
            sensors.add(None)
        # For tied timestamps the web client takes the first valid gauge.
        # Keep every gauge, preferring the one reproducing the station summary.
        def sensor_order(sensor):
            readings = daily.get(sensor) or previous.get((code, sensor), {})
            verified = any(v.get("matches_station_48h") for v in readings.values())
            return (sensor is not None, not verified, sensor or "")
        for sensor in sorted(sensors, key=sensor_order):
            prior = previous.get((code, sensor), {})
            if len(sensors) == 1 and sensor is not None:
                prior = {**previous.get((code, None), {}), **prior}
            selected = {key: {**value, "retained": True} for key, value in prior.items()}
            incoming = {}
            if outcome == "ok" and result and (len(sensors) == 1 or sensor is None):
                incoming["rain_48h"] = result
            if sensor in daily:
                incoming.update(daily[sensor])
            advanced = False
            for key, value in incoming.items():
                existing = selected.get(key)
                when = parse_iso(value["observed_at"])
                if not existing or when >= parse_iso(existing["observed_at"]):
                    advanced |= not existing or when > parse_iso(existing["observed_at"]) or value["value"] != existing["value"]
                    selected[key] = value
            updated_count += advanced
            reading = outcome
            if outcome == "ok":
                reading = "ok" if sensor is None or sensor not in daily_states and (daily.get(sensor) or
                            result and parse_iso(result["observed_at"]).astimezone(TZ).date() != now.astimezone(TZ).date()) else "partial"
                if not incoming or all(selected[key].get("retained") for key in incoming):
                    reading = "partial"
            reading_error = daily_states.get(sensor) if outcome == "ok" else result
            source_url = sensor_urls.get(sensor, station_url)
            rows.append(make_row(code, sensor, geography, selected, reading, now, source_url, reading_error))
            if selected:
                snapshot_rows.append(make_row(code, sensor, geography,
                                              {key: {**value, "retained": True} for key, value in selected.items()},
                                              "ok", now, source_url))

    succeeded = sum(row["reading_status"] in {"ok", "partial"} and
                    any(value["value"] is not None and not value["retained"] for value in row["variables"].values())
                    for row in rows)
    partial = sum(row["reading_status"] == "partial" for row in rows)
    unreachable = sum(row["reading_status"] == "unreachable" or row["reading_error"] == "unreachable" for row in rows)
    with_value = sum(bool(row["last"]) for row in rows)
    fresh = sum(any(value["status"] == "fresh" for value in row["variables"].values()) for row in rows)
    state = "ok" if succeeded == len(rows) and fresh and not partial and not bulk_error else "degraded" if with_value else "unavailable"
    coverage = {"censused": len(rows), "succeeded": succeeded, "failed": len(rows) - succeeded,
                "partial": partial, "updated": updated_count, "unreachable": unreachable, "with_value": with_value,
                "without_value": len(rows) - with_value, "fresh": fresh, "older": with_value - fresh}
    station_coverage = grouped_coverage(rows)
    sensor_coverage = grouped_coverage(rows, sensor_only=True)
    warnings = [bulk_error] if bulk_error else []
    if state != "ok":
        warnings.append(f"CEDOC: {station_coverage['with_value']} stazioni con misure su {station_coverage['censused']}, "
                        f"di cui {station_coverage['fresh']} con misure recenti e {station_coverage['older']} "
                        "con l’ultima misura conservata o in ritardo.")
    report = payload_for(rows, now, checked_at=stamp(now), scan_started_at=stamp(started), status=state,
                         coverage=coverage, station_coverage=station_coverage, sensor_coverage=sensor_coverage,
                         rainfall_coverage=rainfall_coverage(rows, now),
                         warning=" ".join(warnings) or None)
    candidate_snapshot = payload_for(snapshot_rows, now, status="snapshot")

    has_values = validate(report)
    if validate(candidate_snapshot):
        retained_by_key = {(row["station_id"], row["sensor_id"]): row["variables"] for row in snapshot_rows}
        for (code, sensor), measurements in previous.items():
            candidates = retained_by_key.get((code, sensor))
            if candidates is None and sensor is None:
                candidates = next((values for (station, _), values in retained_by_key.items() if station == code), None)
            if not candidates or any(
                not candidates[key]["observed_at"] or
                parse_iso(candidates[key]["observed_at"]) < parse_iso(measurement["observed_at"])
                for key, measurement in measurements.items()
            ):
                raise RuntimeError(f"La nuova acquisizione perderebbe misure CEDOC già verificate: {code}")
        # A total outage refreshes feed health while preserving the last valid snapshot.
        existing_keys = {(r.get("station_id"), r.get("sensor_id")) for r in snapshot.get("stations", [])}
        if (updated_count or snapshot.get("schema_version") != 4
                or any((r["station_id"], r["sensor_id"]) not in existing_keys for r in snapshot_rows)):
            write_json(LAST_VALID, candidate_snapshot)
    elif not has_values and any(row.get("last") for row in live.get("stations", []) + snapshot.get("stations", [])):
        raise RuntimeError("Acquisizione vuota: mantenute le misure CEDOC già pubblicate")

    geographic_rows = [sites[code] for code in sorted(sites)
                       if all(value is not None for value in coordinates(sites[code].get("lat"), sites[code].get("lon")))]
    if geographic_rows != old_geo.get("stations", []):
        write_json(SITES, {"generated_at": stamp(now), "source": SOURCE,
                           "station_count": len(geographic_rows), "stations": geographic_rows})
    if catalog_rows != catalog.get("stations", []):
        write_json(CATALOG, {"generated_at": stamp(now), "source_url": BASE + "/stazioni", "stations": catalog_rows})
    write_json(OUT, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validate", action="store_true", help="Valida i dataset locali senza accedere alla fonte")
    args = parser.parse_args()
    if args.validate:
        report = data_file(OUT)
        has_values = validate(report)
        if LAST_VALID.exists() and not validate(data_file(LAST_VALID)):
            raise ValueError("Snapshot CEDOC senza misure")
        coverage = report["coverage"]
        if (coverage["censused"] != report["station_count"]
                or coverage["succeeded"] + coverage["failed"] != coverage["censused"]
                or bool(coverage["with_value"]) != has_values
                or coverage["with_value"] + coverage["without_value"] != coverage["censused"]
                or coverage["fresh"] + coverage["older"] != coverage["with_value"]
                or report["status"] not in {"ok", "degraded", "unavailable"}):
            raise ValueError("Copertura CEDOC incoerente")
        if report.get("rainfall_coverage") != rainfall_coverage(report["stations"], parse_iso(report["generated_at"])):
            raise ValueError("Copertura per durata CEDOC incoerente")
        for key, sensor_only in (("station_coverage", False), ("sensor_coverage", True)):
            if report[key] != grouped_coverage(report["stations"], sensor_only=sensor_only):
                raise ValueError(f"Copertura CEDOC incoerente: {key}")
        return
    report = acquire(Client())
    print(json.dumps({key: value for key, value in report.items() if key != "stations"}, ensure_ascii=False))
    if report["status"] != "ok" and os.getenv("STRICT_CEDOC") == "1":
        raise RuntimeError(report["warning"])


if __name__ == "__main__":
    main()
