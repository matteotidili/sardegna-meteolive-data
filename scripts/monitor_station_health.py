#!/usr/bin/env python3
"""Monitor automatico: verifica i timestamp reali di DPCN, AM, Ecowitt, CEDOC;
chiede il recupero dei collector inattivi, senza ripubblicare dati vecchi.
Weather Underground rimane disattivata."""
import json
import math
import os
import statistics
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

TITLE = "[MeteoLive] Rete stazioni non aggiornata"
# WU temporaneamente spenta su richiesta: NON e' un guasto da riparare
# e NON deve tenere aperta una segnalazione quando DPCN e AM sono sane.
WU_ACTIVE = False
SOURCES = {
    "DPCN": ("data/stations.json", 30, "temp"),
    "MeteoNetwork": ("data/meteonetwork.json", 90, "temp"),
    "Aeronautica Militare": ("data/am.json", 60, "temp"),
    "Ecowitt": ("data/ecowitt.json", 90, "temp"),
    # Le misure CEDOC sono pluviometriche: controllare la pioggia,
    # non la temperatura che in questo dataset non e' prevista.
    "CEDOC": ("data/cedoc.json", 180, "rain_48h"),
    "Weather Underground": ("data/wunderground.json", 95, "temp"),
}

def parse_time(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None

def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

def station_age_stats(rows, now, freshness_limit, measure):
    stamps = []
    for row in rows:
        value = row.get(measure) if isinstance(measure, str) else None
        if isinstance(measure, tuple):
            value = next((row.get(key) for key in measure
                          if isinstance(row.get(key), (int, float)) and not isinstance(row.get(key), bool)), None)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
            continue
        stamp = parse_time(row.get("last"))
        if stamp and stamp <= now + timedelta(minutes=5):
            stamps.append(stamp)
    ages = sorted(max(0.0, (now - stamp).total_seconds() / 60) for stamp in stamps)
    if not ages:
        return {"fresh": 0, "measured": 0, "median_age_min": None, "p95_age_min": None}
    return {
        "fresh": sum(age <= freshness_limit for age in ages),
        "measured": len(ages),
        "median_age_min": round(statistics.median(ages), 1),
        "p95_age_min": round(ages[max(0, math.ceil(len(ages) * 0.95) - 1)], 1),
    }

def evaluate(now):
    health = read("data/wunderground_app_api_health.json")
    report = {}
    for name, (path, limit, measure) in SOURCES.items():
        data = read(path)
        rows = data.get("stations") or []
        rows = [row for row in rows if isinstance(row, dict)]
        ages = station_age_stats(rows, now, limit, measure)
        usable = [
            parse_time(row.get("last"))
            for row in rows if isinstance(row.get(measure), (int, float))
        ]
        usable = [dt for dt in usable if dt and dt <= now + timedelta(minutes=5)]
        latest = max(usable, default=None)
        count = ages["fresh"]
        info = {
            "status": "ok" if count else "stale",
            "stations": len(rows), "fresh": count, "measured": ages["measured"], "limit_min": limit,
            "median_age_min": ages["median_age_min"], "p95_age_min": ages["p95_age_min"],
            "latest": latest.isoformat().replace("+00:00", "Z") if latest else None,
        }
        if name in ("DPCN", "Aeronautica Militare", "MeteoNetwork"):
            checked = parse_time(data.get("checked_at"))
            age = (now-checked).total_seconds()/60 if checked and checked <= now else None
            info["checked_at"] = data.get("checked_at")
            info["acquisition_age_min"] = age
            # MeteoHub and AM are retried independently before their data go stale.
            recovery_limit = 9
            info["recovery_due"] = name != "MeteoNetwork" and (age is None or age >= recovery_limit)
            if age is None or age > 30:
                info["status"] = "acquisition_stale"
            elif not count:
                info["status"] = "source_delayed"
            elif name == "MeteoNetwork" and age >= 30:
                info["status"] = "mnw_pipeline_delayed"
        if name == "Ecowitt":
            checked = parse_time(data.get("checked_at") or data.get("generated_at"))
            age = (now-checked).total_seconds()/60 if checked and checked <= now else None
            info["checked_at"] = data.get("checked_at") or data.get("generated_at")
            info["acquisition_age_min"] = age
            info["recovery_due"] = age is None or age >= 4  # clock ticks every 5 min, allow collection latency
            if age is None or age >= 15:
                info["status"] = "acquisition_stale"
            elif not count:
                info["status"] = "source_delayed"
        if name == "CEDOC":
            checked = parse_time(data.get("checked_at") or data.get("generated_at"))
            age = (now - checked).total_seconds() / 60 if checked and checked <= now else None
            info["checked_at"] = data.get("checked_at") or data.get("generated_at")
            info["acquisition_age_min"] = age
            info["recovery_due"] = age is None or age >= 14
            if info["recovery_due"]:
                info["status"] = "acquisition_stale"
            elif data.get("status") == "degraded":
                info["status"] = "degraded"
        if name == "Weather Underground" and not WU_ACTIVE:
            info["status"] = "paused"
            info["fresh"] = 0
        elif name == "Weather Underground" and health.get("status") == "cooldown":
            info["status"] = "api_throttled"
            info["blocked_until"] = health.get("blocked_until")
            info["reason"] = str(health.get("last_error") or "API throttled")[:100]
        report[name] = info
    # Via Marco Polo e' il controllo sentinella del collector amatoriale: il suo
    # feed deve essere ripollato ogni 5 minuti e non deve restare indietro oltre 10.
    local_data = read("data/local_stations.json")
    local_rows = [row for row in (local_data.get("stations") or []) if isinstance(row, dict)]
    iglesias = next((r for r in local_rows if isinstance(r, dict)
                     and r.get("station_id") == "iglesias-marco-polo-ecowitt"), None)
    observed = parse_time(iglesias.get("last")) if iglesias else None
    age = (now - observed).total_seconds() / 60 if observed and observed <= now + timedelta(minutes=5) else None
    checked = parse_time(local_data.get("checked_at") or local_data.get("generated_at"))
    check_age = (now - checked).total_seconds()/60 if checked and checked <= now else None
    fresh = age is not None and age <= 10 and isinstance(iglesias.get("temp"), (int, float))
    local_check_stale = check_age is None or check_age >= 4
    local_measure = station_age_stats(local_rows, now, 60, (
        "temp", "rh", "pressure_hpa", "dewpoint_c", "wind_kmh", "gust_kmh",
        "rain_today", "rain_rate", "rain_48h"))
    report["Stazioni locali"] = {
        "status": "acquisition_stale" if local_check_stale else "ok" if fresh else "source_delayed",
        "stations": len(local_rows), "fresh": local_measure["fresh"],
        "measured": local_measure["measured"], "limit_min": 60,
        "median_age_min": local_measure["median_age_min"], "p95_age_min": local_measure["p95_age_min"],
        "latest": max((stamp for row in local_rows if (stamp := parse_time(row.get("last")))
                       and stamp <= now + timedelta(minutes=5)), default=None),
        "checked_at": local_data.get("checked_at") or local_data.get("generated_at"),
        "acquisition_age_min": check_age, "recovery_due": local_check_stale,
    }
    if report["Stazioni locali"]["latest"]:
        report["Stazioni locali"]["latest"] = report["Stazioni locali"]["latest"].isoformat().replace("+00:00", "Z")
    report["Iglesias · Via Marco Polo"] = {
        "status": "ok" if fresh else "source_delayed",
        "stations": 1 if iglesias else 0, "fresh": 1 if fresh else 0,
        "limit_min": 10,
        "latest": observed.isoformat().replace("+00:00", "Z") if observed else None,
        "age_min": age, "acquisition_age_min": check_age, "recovery_due": False,
    }
    return report

def github(method, path, payload=None):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    repo = os.environ["GITHUB_REPOSITORY"]
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        "https://api.github.com/repos/"+repo+path, method=method, data=data,
        headers={"Accept":"application/vnd.github+json",
                 "Authorization":"Bearer "+token,
                 "Content-Type":"application/json",
                 "X-GitHub-Api-Version":"2022-11-28",
                 "User-Agent":"MeteoLive-health-monitor"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            b=r.read()
            return json.loads(b) if b else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError("GitHub "+method+" "+path+" HTTP "+str(e.code)) from None

def description(report, now):
    lines = [
        "Controllo automatico Sardegna MeteoLive. Nessun dato e' simulato o cancellato.",
        "", "Controllo UTC: "+now.isoformat(timespec="minutes"), "",
        "| Rete | Stato | Ultima osservazione (UTC) | Fresche / misurate | Mediana età (min) | P95 età (min) | Acquisizione (min) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for name, v in report.items():
        lines.append("| "+name+" | "+v["status"]+" | "+str(v.get("latest") or "—")
                     +" | "+str(v.get("fresh",0))+"/"+str(v.get("measured",v.get("stations",0)))
                     +" | "+str(v.get("median_age_min") or "—")
                     +" | "+str(v.get("p95_age_min") or "—")
                     +" | "+str(round(v["acquisition_age_min"],1) if isinstance(v.get("acquisition_age_min"),(int,float)) else "—")
                     +" |")
    wu=report["Weather Underground"]
    if wu["status"]=="paused":
        lines += ["", "WU sospesa volontariamente. Nessuna interrogazione API o recupero automatico."]
    if wu["status"]=="api_throttled":
        lines += ["", "WU: limitazione applicata dal fornitore ("+
                  wu.get("reason","quota")+"). Prossima prova non prima di "+
                  str(wu.get("blocked_until"))+
                  ". Questo monitor NON forza interrogazioni e NON modifica la chiave."]
    lines += ["", "Il buon esito di una GitHub Action non garantisce la consegna di nuove osservazioni."]
    return "\n".join(lines)

def sync_issue(report, now):
    rows=github("GET","/issues?state=all&per_page=100")
    issue=next((x for x in rows if x.get("title")==TITLE and "pull_request" not in x),None)
    degraded=any(v["status"] not in ("ok","paused") for v in report.values())
    if not degraded:
        if issue and issue.get("state")=="open":
            github("PATCH","/issues/"+str(issue["number"]),
                   {"state":"closed","state_reason":"completed",
                    "body":description(report,now)+"\n\nReti di nuovo aggiornate."})
        return
    body=description(report,now)
    if issue:
        if issue["state"]=="closed":
            github("PATCH","/issues/"+str(issue["number"]),{"state":"open","body":body})
        else:
            # Evita modifiche e notifiche ogni 15 minuti se la diagnosi
            # e' invariata. Aggiorna solo sui cambi di stato/blocco.
            previous=issue.get("body") or ""
            same_states=all(
                "| "+name+" | "+value["status"]+" |" in previous
                for name,value in report.items()
            )
            same_block=(report["Weather Underground"].get("blocked_until") or "") in previous
            if not same_states or not same_block:
                github("PATCH","/issues/"+str(issue["number"]),{"body":body})
    else:
        created=github("POST","/issues",{"title":TITLE,"body":body})
        print("MONITOR: segnalazione aperta",created.get("html_url"),flush=True)

def self_repair(report, now):
    # Un collettore non disponibile non deve bloccare le altre reti:
    # recuperi indipendenti, senza riattivare Weather Underground.
    targets = [
        # MeteoHub's collector enforces 10 minutes (max 6/hour vs default 10/hour).
        (("DPCN",), "update-meteohub.yml", 8),
        (("Aeronautica Militare",), "update-am.yml", 8),
        (("Ecowitt",), "update-ecowitt.yml", 4),
        (("CEDOC",), "update-cedoc.yml", 12),
        # One local sweep covers all local feeds and MeteoProject.
        (("Stazioni locali",), "update-local-stations.yml", 4),
    ]
    # ISPRA schedules can be delayed by hours. Reuse this monitor and the
    # workflow run history, even if a collector returned unchanged data.
    for dataset in ("mareografico", "ron"):
        if not Path(f"data/{dataset}.json").exists():
            continue
        data = read(f"data/{dataset}.json")
        stamps = [parse_time(r.get("last")) for r in data.get("stations") or [] if isinstance(r,dict)]
        latest = max((t for t in stamps if t and t <= now),default=None)
        published = parse_time(data.get("generated_at"))
        if not latest or not published or published > now or (now-latest).total_seconds() >= 600 or (now-published).total_seconds() >= 600:
            report[dataset] = {"status":"stale"}
            targets.append(((dataset,), f"update-{dataset}.yml", 10))
    # Recover skipped schedules only when the source has advanced.
    for path,workflow,minutes,inputs,field in (
        ("thermal/latest","update-thermal-maps.yml",5,
         ("stations","am","ecowitt","meteonetwork","local_stations","meteoproject"),"temp"),
        ("station_history_24h","update-station-history.yml",15,
         ("stations","am","ecowitt","meteonetwork"),"temp"),
        ("rain_48h","update-rain48.yml",15,("stations","weatherlink"),"rain_today"),
    ):
        output = Path(f"data/{path}.json")
        if not output.exists():
            continue
        generated = parse_time(read(str(output)).get("generated_at"))
        if generated and 0 <= (now-generated).total_seconds() < minutes*60:
            continue
        stamps = (parse_time(row.get("last")) for name in inputs
                  for row in read(f"data/{name}.json").get("stations") or []
                  if isinstance(row,dict) and isinstance(row.get(field),(int,float)))
        if any(t and 0 <= (now-t).total_seconds() <= 90*60 and
               (not generated or generated > now or t > generated) for t in stamps):
            report[path] = {"status":"stale"}
            targets.append(((path,),workflow,minutes))
    shared = None
    def active(run):
        return run.get("status") in {"queued", "requested", "waiting", "pending", "in_progress"}
    for networks, workflow, cooldown_min in targets:
        stale = [n for n in networks if report[n].get("recovery_due",
                  report[n]["status"] == "stale")]
        if not stale:
            continue
        if workflow == "update-meteohub.yml":
            # A partial extraction may have refreshed only MNW. Its timestamp
            # enforces the same provider cooldown without refreshing DPCN.
            mnw_age=report.get("MeteoNetwork",{}).get("acquisition_age_min")
            if mnw_age is not None and 0 <= mnw_age < 9:
                print("MONITOR: estrazione condivisa recente, DPCN ancora in ritardo",flush=True)
                continue
        runs=github("GET","/actions/workflows/"+workflow+"/runs?per_page=12").get("workflow_runs",[])
        if any(active(x) for x in runs):
            print("MONITOR: già attivo o in coda",workflow,flush=True)
            continue
        if workflow in ("update-meteohub.yml", "update-am.yml", "update-ecowitt.yml"):
            if shared is None:
                shared=github("GET","/actions/workflows/update-observations.yml/runs?per_page=10").get("workflow_runs",[])
            busy = False
            for run in filter(active,shared):
                if run["status"] != "in_progress" or not run.get("id"):
                    busy = True
                    break
                jobs=github("GET",f"/actions/runs/{run['id']}/jobs").get("jobs",[])
                network=workflow[7:-4]
                matching=[j for j in jobs if j["name"]=="Aggiorna "+network]
                if not matching or any(active(j) for j in matching):
                    busy=True
                    break
            if busy:
                print("MONITOR: ciclo comune in corso",workflow,flush=True)
                continue
        failures=0
        for run in runs[:3]:
            if run.get("conclusion") not in {"failure","timed_out"}: break
            failures+=1
        if failures >= 2:
            cooldown_min = min(20, cooldown_min * 2)
        if any(t and (now-t).total_seconds()<cooldown_min*60 for t in
               [parse_time(x.get("created_at")) for x in runs]):
            print("MONITOR: tentativo recente per "+workflow+", nessun doppio avvio",flush=True)
            continue
        github("POST","/actions/workflows/"+workflow+"/dispatches",{"ref":"main"})
        print("MONITOR: ripristino automatico richiesto per",", ".join(stale),flush=True)

# Normal and historical age limits in minutes, matching the public client.
WINDOWS = {"stations": (30,180), "meteonetwork": (90,180), "am": (90,240),
           "ecowitt": (30,180), "meteoproject": (60,180), "local_stations": (30,180),
           "mareografico": (30,90), "ron": (30,90), "cedoc": (90,180)}

def audit_rows(now):
    for network,(fresh,old) in WINDOWS.items():
        path = Path(f"data/{network}.json")
        if not path.exists():
            print(f"::warning::Dataset assente {network}")
            continue
        rows = read(str(path)).get("stations") or []
        for row in rows:
            if not isinstance(row,dict):
                continue
            stamp = parse_time(row.get("last"))
            age = round((now-stamp).total_seconds()/60,2) if stamp else None
            reason = ""
            if age is None or age < -5:
                state = "non disponibile"
                reason = "timestamp mancante o invalido" if age is None else "timestamp futuro"
            elif not any(isinstance(row.get(k),(float,int)) and math.isfinite(row[k])
                         for k in ("temp","rh","pressure_hpa","wind_kmh","rain_rate","rain_today","rain_48h",
                                   "rain_3d","rain_4d","tmin","tmax","sea_level_m","water_temp_c",
                                   "wave_height_significant_m")):
                state,reason = "non disponibile","nessuna misura valida"
            else:
                state = "aggiornata" if age <= fresh else "in ritardo" if age <= old else "obsoleta"
            key = row.get("station_id") or f"{row.get('name')}@{row.get('lat')},{row.get('lon')}"
            yield [network,str(key),row.get("name"),row.get("last"),age,state,reason,fresh,old]

def audit_summary(now):
    from collections import Counter
    counts = {name:Counter() for name in WINDOWS}
    best = {}
    rank = {"aggiornata":0, "in ritardo":1, "obsoleta":2, "non disponibile":3}
    for item in audit_rows(now):
        # CEDOC may publish several sensors for a single physical station.
        key = (item[0],item[1])
        if key not in best or rank[item[5]] < rank[best[key]]:
            best[key] = item[5]
        if item[5] != "aggiornata":
            print("FRESHNESS",json.dumps(item,ensure_ascii=False))
    for (name,_),state in best.items():
        counts[name][state] += 1
    for name,c in counts.items():
        total = sum(c.values())
        if not total or (c["obsoleta"]+c["non disponibile"])*4 >= total or not c["aggiornata"]:
            print(f"::warning::{name} - copertura osservazioni da verificare {dict(c)}")
        print("COPERTURA",name,dict(c))


def main():
    now=datetime.now(timezone.utc)
    audit_summary(now)
    report=evaluate(now)
    for name,v in report.items():
        print("MONITOR",name,v["status"],str(v.get("fresh",0))+"/"+str(v.get("measured",v.get("stations",0))),
              v.get("latest"),"median",v.get("median_age_min"),"p95",v.get("p95_age_min"),
              "checked",v.get("checked_at"),"check_age_min",v.get("acquisition_age_min"),flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
            f.write(description(report,now)+"\n")
    if not (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")):
        return
    # Su richiesta dell'utente, nessuna issue automatica: creazioni e cambi
    # di stato possono generare email GitHub. Diagnosi e orari restano nel
    # log e nel riepilogo Actions; il recupero automatico rimane attivo.
    self_repair(report,now)  # un'automazione rotta deve risultare fallita

if __name__=="__main__":
    main()

