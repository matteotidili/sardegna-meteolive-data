#!/usr/bin/env python3
"""MeteoNetwork via MeteoHub, flusso indipendente dalla rete DPCN."""
import json, os, re, sys, urllib.parse, urllib.error
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from update_meteohub import api, login, unpack, parse_dt, mval, get_id, wait_for_request, SARDINIA_BOUNDING_BOX

UTC = timezone.utc
ROME = ZoneInfo("Europe/Rome")
OUT = Path("data/meteonetwork.json")
PLACES = Path(__file__).resolve().parents[1] / "config" / "meteonetwork_places.json"
DATASET = "mnw"  # MeteoHub catalog: dataset id=mnw, name=meteonetwork
TEMP, RH, DIR, WIND, GUST, RAIN = "B12101", "B13003", "B11001", "B11002", "B11041", "B13011"
VAR = {TEMP, RH, DIR, WIND, GUST, RAIN}
MIDNIGHT_LOOKBACK_MINUTES = 180
SARDINIA = (38.75, 41.4, 7.7, 10.3)

def load_station_places():
    """Local display labels only: source codes remain the station identity."""
    try:
        places = json.loads(PLACES.read_text(encoding="utf-8"))
        return {code.strip().casefold(): name.strip() for code, name in places.items()
                if isinstance(code, str) and isinstance(name, str) and name.strip()}
    except (OSError, ValueError, AttributeError):
        return {}

def named_station(station, places):
    result = dict(station)
    code = result.get("station_code")
    if not isinstance(code, str) or not code.strip():
        # Older published rows have no separate code. Only recognize the exact
        # MeteoHub MNW identity format; do not infer a code from a locality name.
        match = re.fullmatch(r"mnw-(srd\d{3})-\d+\.\d{4}-\d+\.\d{4}",
                             str(result.get("station_id", "")), re.IGNORECASE)
        code = match.group(1) if match else None
    if code:
        code = code.strip().casefold()
        result["station_code"] = code
        result["name"] = places.get(code, result.get("name") or code)
    return result

def apply_station_names(doc, places=None):
    places = load_station_places() if places is None else places
    stations = [named_station(station, places) for station in doc["stations"]]
    stations.sort(key=lambda station: (station["name"].casefold(), station["station_id"]))
    return {**doc, "stations": stations, "station_count": len(stations)}

def iso(dt):
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")

def fnum(value, lo, hi):
    try:
        n = float(value)
        return round(n, 2) if lo <= n <= hi else None
    except (TypeError, ValueError, OverflowError):
        return None

def build_request(now=None):
    now = now or datetime.now(UTC)
    local_now = now.astimezone(ROME)
    start_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    # La serie MNW restituisce osservazioni puntuali, non estremi del sensore.
    # Chiedere l'intero giorno nello stesso prelievo consente il recupero dopo
    # un fermo del workflow senza aumentare il numero di richieste.
    if local_now.hour * 60 + local_now.minute < MIDNIGHT_LOOKBACK_MINUTES:
        start_local -= timedelta(minutes=MIDNIGHT_LOOKBACK_MINUTES)
    return {
        "request_name": "sardegna-meteolive-mnw",
        "reftime": {"from": iso(start_local), "to": iso(local_now)},
        "dataset_names": [DATASET],
        "output_format": "json",
        "only_reliable": True,
        "filters": {
            "bounding_box": SARDINIA_BOUNDING_BOX.copy(),
            "product": [{"code": k, "active": True} for k in sorted(VAR)],
        },
    }

def should_poll(path=OUT, now=None):
    now = now or datetime.now(UTC)
    if os.environ.get("FORCE_UPDATE", "").lower() in ("true", "yes", "1"):
        return True
    if not path.exists():
        return True
    try:
        last = parse_dt(json.loads(path.read_text()).get("checked_at", ""))
        return (now - last).total_seconds() >= 25 * 60
    except (KeyError, TypeError, ValueError):
        return True

def quota_available(token):
    # Keep one extraction in reserve for the existing DPCN collector.
    try:
        d = api("GET", "/api/hourly", token)
        if isinstance(d, dict) and d.get("remaining") is not None and int(d["remaining"]) < 2:
            print("Quota MeteoHub insufficiente: salto MNW, DPCN invariata")
            return False
    except Exception as exc:
        print("Verifica quota non disponibile:", type(exc).__name__)
        return False
    return True

def latest(entries):
    return max(entries, key=lambda x: x[0]) if entries else (None, None, None)

def aggregate(raw, now=None):
    now = now or datetime.now(UTC)
    stations_by_key = {}
    max_dt, checked_records = None, 0
    for line in unpack(raw).decode("utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(line)
            # L'estrazione ora puo' contenere DPCN e MNW insieme.
            # Mai etichettare stazioni DPCN come MeteoNetwork.
            if rec.get("network") != DATASET:
                continue
            dt = parse_dt(rec["date"])
            data = rec.get("data") or []
            meta = data[0].get("vars") or {}
            name = mval(meta, "B01019")
            lat = fnum(mval(meta, "B05001"), -90, 90)
            lon = fnum(mval(meta, "B06001"), -180, 180)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            continue
        if not name or lat is None or lon is None:
            continue
        if not (SARDINIA[0] <= lat <= SARDINIA[1] and SARDINIA[2] <= lon <= SARDINIA[3]):
            continue
        if dt > now + timedelta(minutes=10) or dt < now - timedelta(days=2):
            continue
        checked_records += 1
        max_dt = dt if max_dt is None else max(max_dt, dt)
        key = (str(name).strip(), lat, lon)
        if key not in stations_by_key:
            stations_by_key[key] = {
                "name": key[0], "lat": lat, "lon": lon,
                "elev": fnum(mval(meta, "B07030"), -100, 2100),
                "vars": defaultdict(list),
            }
        st = stations_by_key[key]
        for item in data[1:]:
            for code, obj in (item.get("vars") or {}).items():
                if code not in VAR or not isinstance(obj, dict):
                    continue
                try:
                    val = float(obj.get("v"))
                    if abs(val) < 1e7:
                        st["vars"][code].append((dt, val, item.get("timerange")))
                except (TypeError, ValueError, OverflowError):
                    pass
    stations = []
    local_day_date = now.astimezone(ROME).date()
    local_day = local_day_date.isoformat()
    for (name, lat, lon), st in stations_by_key.items():
        vs = st["vars"]
        timestamp = max((t for arr in vs.values() for t, _, _ in arr), default=None)
        if timestamp is None:
            continue
        tk = latest(vs[TEMP])[1]
        temp = fnum(tk - 273.15, -45, 55) if tk is not None and 170 <= tk <= 350 else None
        # MeteoHub fornisce le osservazioni campionate della giornata.
        # Si calcolano i due estremi soltanto sui campioni di temperatura
        # realmente presenti oggi (fuso Europe/Rome), non su valori inventati
        # o sulle misure della sera precedente incluse nella finestra notturna.
        daily_temp_by_time = {}
        for observed_at, kelvin, _ in vs[TEMP]:
            if observed_at > now + timedelta(minutes=5):
                continue
            if observed_at.astimezone(ROME).date() != local_day_date:
                continue
            celsius = fnum(kelvin - 273.15, -45, 55) if 170 <= kelvin <= 350 else None
            if celsius is not None:
                daily_temp_by_time[observed_at] = celsius
        today_temps = list(daily_temp_by_time.values())
        sample_times = sorted(daily_temp_by_time)
        max_gap_minutes = max(
            ((right - left).total_seconds() / 60 for left, right in zip(sample_times, sample_times[1:])),
            default=None,
        )
        day_start = datetime.combine(local_day_date, datetime.min.time(), ROME)
        start_gap_minutes = ((sample_times[0] - day_start).total_seconds() / 60
                             if sample_times else None)
        end_gap_minutes = ((now - sample_times[-1]).total_seconds() / 60
                           if sample_times else None)
        complete_sample_window = (bool(today_temps) and max_gap_minutes is not None
                                  and max_gap_minutes <= 30
                                  and start_gap_minutes is not None and 0 <= start_gap_minutes <= 30
                                  and end_gap_minutes is not None and 0 <= end_gap_minutes <= 30)
        tmin = round(min(today_temps), 1) if today_temps else None
        tmax = round(max(today_temps), 1) if today_temps else None
        rh = fnum(latest(vs[RH])[1], 0, 100)
        wind_ms = fnum(latest(vs[WIND])[1], 0, 90)
        gust_ms = fnum(latest(vs[GUST])[1], 0, 120)
        daily_gusts = [fnum(value, 0, 120) for observed_at, value, _ in vs[GUST]
                       if observed_at.astimezone(ROME).date() == local_day_date]
        daily_gusts = [value for value in daily_gusts if value is not None]
        wdir = fnum(latest(vs[DIR])[1], 0, 360)
        # BUFR B13011 is interval rainfall, not necessarily today's cumulative rainfall.
        rain_v, rain_tr = latest(vs[RAIN])[1:]
        rain_rate = None
        if rain_v is not None and isinstance(rain_tr, (list, tuple)) and len(rain_tr) >= 3:
            indicator, _, duration = rain_tr[:3]
            if indicator in (1, 2) and duration in (60, 3600):
                rain_rate = fnum(rain_v * (3600 / duration), 0, 500)
        if all(v is None for v in (temp, rh, wind_ms, rain_rate)):
            continue
        station_id = f"mnw-{name.casefold().replace(' ', '-')}-{lat:.4f}-{lon:.4f}"
        stations.append({
            "station_id": station_id, "station_code": name,
            "name": name, "network": "meteonetwork",
            "lat": lat, "lon": lon, "elev": st["elev"],
            "temp": temp, "tmin": tmin, "tmax": tmax, "rh": rh,
            "extrema_source": "meteohub_mnw_sampled" if today_temps else None,
            "extrema_samples": len(today_temps),
            "extrema_day": local_day,
            # La finestra contiene lo storico richiesto, ma i dati restano
            # estremi campionati: finestre con buchi ampi sono esplicitamente
            # incomplete e non equivalgono a estremi strumentali assoluti.
            "extrema_coverage": "sampled_full_window" if complete_sample_window else "partial_or_unverified",
            "extrema_max_gap_minutes": round(max_gap_minutes, 1) if max_gap_minutes is not None else None,
            "extrema_start_gap_minutes": round(start_gap_minutes, 1) if start_gap_minutes is not None else None,
            "extrema_end_gap_minutes": round(end_gap_minutes, 1) if end_gap_minutes is not None else None,
            "wind_kmh": round(wind_ms * 3.6, 1) if wind_ms is not None else None,
            "wind_dir": wdir,
            "gust_kmh": round(gust_ms * 3.6, 1) if gust_ms is not None else None,
            "gust_day_max_kmh": round(max(daily_gusts) * 3.6, 1) if daily_gusts else None,
            "gust_day": local_day,
            "gust_day_source": "meteohub_mnw_sampled_B11041" if daily_gusts else None,
            "gust_samples": len(daily_gusts),
            "rain_rate": rain_rate, "rain_today": None, "pressure_hpa": None,
            "last": iso(timestamp),
            "available": {
                "temp": temp is not None, "rh": rh is not None,
                "wind": wind_ms is not None, "wind_dir": wdir is not None,
                "gust": gust_ms is not None, "rain": rain_rate is not None,
            },
            "source_url": "https://www.meteonetwork.it/rete/livemap/",
        })
    if not stations:
        raise ValueError(f"MNW: nessuna stazione sarda con osservazioni valide ({checked_records} record sardi)")
    return apply_station_names({
        "generated_at": iso(max_dt), "checked_at": iso(now), "local_day": local_day,
        "source": "MeteoHub / MeteoNetwork",
        "license": "CC BY - MeteoNetwork / Agenzia ItaliaMeteo",
        "station_count": len(stations), "stations": stations,
    })


def preserve_previous(doc, path=OUT):
    """Keep missing stations with their original observation time (max 48h)."""
    places = load_station_places()
    doc = apply_station_names(doc, places)
    if not path.exists():
        return doc
    try:
        prev = json.loads(path.read_text())
        found = {s["station_id"] for s in doc["stations"]}
        kept = 0
        current = parse_dt(doc["checked_at"])
        current_day = doc.get("local_day")
        previous_by_id = {s.get("station_id"): s for s in prev.get("stations", [])
                          if isinstance(s, dict) and s.get("station_id")}
        for station in doc["stations"]:
            old = previous_by_id.get(station.get("station_id"))
            if not old or old.get("extrema_day") != current_day:
                continue
            old_min = fnum(old.get("tmin"), -60, 65)
            old_max = fnum(old.get("tmax"), -60, 65)
            values_min = [v for v in (old_min, fnum(station.get("tmin"), -60, 65)) if v is not None]
            values_max = [v for v in (old_max, fnum(station.get("tmax"), -60, 65)) if v is not None]
            if values_min:
                station["tmin"] = min(values_min)
            if values_max:
                station["tmax"] = max(values_max)
            if old_min is not None or old_max is not None:
                station["extrema_source"] = "meteohub_mnw_sampled+retained_same_day"
                station["extrema_coverage"] = "partial_or_unverified"
                station["extrema_samples"] = max(
                    int(old.get("extrema_samples") or 0), int(station.get("extrema_samples") or 0))
            old_gust = fnum(old.get("gust_day_max_kmh"), 0, 450) if old.get("gust_day") == current_day else None
            new_gust = fnum(station.get("gust_day_max_kmh"), 0, 450)
            if old_gust is not None:
                station["gust_day_max_kmh"] = max(v for v in (old_gust, new_gust) if v is not None)
                station["gust_day_source"] = "meteohub_mnw_sampled_B11041+retained_same_day"
                station["gust_samples"] = max(int(old.get("gust_samples") or 0), int(station.get("gust_samples") or 0))
        for station in prev.get("stations", []):
            if not isinstance(station, dict):
                continue
            sid = station.get("station_id")
            last = station.get("last")
            if not sid or sid in found or not last:
                continue
            try:
                age = (current - parse_dt(last)).total_seconds()
            except (TypeError, ValueError):
                continue
            if 0 <= age <= 48 * 3600:
                found.add(sid)
                doc["stations"].append(named_station(station, places))
                kept += 1
        doc["stations"].sort(key=lambda s: (s["name"].casefold(), s["station_id"]))
        doc["station_count"] = len(doc["stations"])
        doc["retained_previous_station_count"] = kept
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return doc

def main():
    if not should_poll():
        print("MNW: acquisizione recente, nessuna richiesta")
        return
    token = login()
    if not quota_available(token):
        return
    rid = None
    try:
        try:
            response = api("POST", "/api/data", token, build_request())
        except urllib.error.HTTPError as exc:
            error_body = exc.read(900).decode("utf-8", "replace")
            print("MeteoHub MNW: errore estrazione", exc.code, error_body[:700])
            if exc.code in (403, 404):
                print("Dataset MNW non accessibile con queste credenziali/richiesta: DPCN invariata")
                return
            raise
        rid = get_id(response)
        if rid is None:
            raise RuntimeError("MeteoHub: request_id mancante")
        filename = wait_for_request(token, rid)
        raw = api("GET", "/api/data/" + urllib.parse.quote(str(filename), safe=""),
                  token, timeout=240, parse_json=False)
        doc = preserve_previous(aggregate(raw if isinstance(raw, bytes) else json.dumps(raw).encode()))
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"MeteoHub MNW: {doc['station_count']} stazioni sarde, ultima osservazione {doc['generated_at']}")
    finally:
        if rid is not None:
            try:
                api("DELETE", f"/api/requests/{urllib.parse.quote(str(rid), safe='')}", token)
            except Exception as exc:
                print("Pulizia richiesta MNW non riuscita:", type(exc).__name__, file=sys.stderr)

if __name__ == "__main__":
    main()
