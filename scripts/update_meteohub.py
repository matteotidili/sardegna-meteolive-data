#!/usr/bin/env python3
"""Scarica le osservazioni DPCN Sardegna da MeteoHub e genera data/stations.json."""
from __future__ import annotations

import gzip, io, json, math, os, sys, time, urllib.parse, urllib.request, zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://meteohub.agenziaitaliameteo.it"
ROME = ZoneInfo("Europe/Rome")
UTC = timezone.utc
OUT = Path("data/stations.json")
# MeteoHub: quota predefinita 10 estrazioni/ora per account.
# Intervallo minimo di 10 min: massimo 6 estrazioni/ora, con margine
# rispetto alla quota MeteoHub di 10/ora e agli altri utilizzi dell'account.
# I workflow possono controllare ogni 5 min, ma questo limite vale per
# tutte le esecuzioni concorrenti grazie al lock e al JSON condiviso.
MIN_RUN_INTERVAL_MIN = 10
# Nei primi 180 minuti del giorno includi nella finestra anche le ultime
# tre ore del giorno precedente: cosi' la richiesta non e' vuota durante
# il rollover del dataset e i dati notturni possono essere ricevuti subito.
# I cumulati e gli estremi sono sempre filtrati per il giorno osservativo.
MIDNIGHT_LOOKBACK_MINUTES = 180
# Filter at the source: MNW also contains stations outside Sardinia. Downloading
# the national network all day can exceed MeteoHub's disk quota.
SARDINIA_BOUNDING_BOX = {"lonmin": 7.7, "latmin": 38.75, "lonmax": 10.3, "latmax": 41.4}

V_TEMP="B12101"; V_RH="B13003"; V_WDIR="B11001"; V_WSPD="B11002"; V_GUST="B11041"; V_RAIN="B13011"
DESIRED={V_TEMP,V_RH,V_WDIR,V_WSPD,V_GUST,V_RAIN}

def api(method, path, token=None, body=None, timeout=120, parse_json=True):
    data=None
    headers={"User-Agent":"sardegna-meteolive/1.0"}
    if body is not None:
        data=json.dumps(body).encode("utf-8")
        headers["Content-Type"]="application/json"
    if token:
        headers["Authorization"]=f"Bearer {token}"
    req=urllib.request.Request(BASE+path,data=data,headers=headers,method=method)
    with urllib.request.urlopen(req,timeout=timeout) as resp:
        raw=resp.read()
        ctype=resp.headers.get("Content-Type","")
        if parse_json and ("json" in ctype or raw[:1] in (b"{",b"[")):
            return json.loads(raw.decode("utf-8"))
        return raw

def login():
    username=os.environ.get("METEOHUB_USERNAME")
    password=os.environ.get("METEOHUB_PASSWORD")
    if not username or not password:
        raise RuntimeError("Mancano METEOHUB_USERNAME/METEOHUB_PASSWORD nei GitHub Secrets")
    res = api("POST", "/auth/login", body={"username": username, "password": password})

    if isinstance(res, str):
        token = res.strip().strip('"')
    elif isinstance(res, dict):
        token = res.get("access_token") or res.get("token") or res.get("access")
    else:
        token = None

    if not token:
        raise RuntimeError("Token MeteoHub non trovato nella risposta di login")

    disable_success_notifications(token)
    return token

def disable_success_notifications(token):
    """Verify the account preference before submitting any extraction.

    MeteoHub always emails failures; those require a mailbox rule if the user
    wants no mail at all. There is no documented per-extraction email flag.
    """
    profile = api("GET", "/auth/profile", token)
    if not isinstance(profile, dict) or profile.get("notify_on_successful_request") is not False:
        # PATCH returns 204 with an empty body; do not try to decode it as JSON.
        api("PATCH", "/auth/profile", token,
            {"notify_on_successful_request": False}, parse_json=False)
        profile = api("GET", "/auth/profile", token)
    if not isinstance(profile, dict) or profile.get("notify_on_successful_request") is not False:
        raise RuntimeError("Notifiche email MeteoHub non disattivate: nessuna estrazione avviata")
    print("MeteoHub: notifiche email delle estrazioni riuscite disattivate e verificate")

def request_body():
    now_local=datetime.now(ROME)
    start_local=now_local.replace(hour=0,minute=0,second=0,microsecond=0)
    if now_local.hour*60+now_local.minute<MIDNIGHT_LOOKBACK_MINUTES:
        start_local-=timedelta(minutes=MIDNIGHT_LOOKBACK_MINUTES)
    iso=lambda d:d.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00","Z")
    return {
        "request_name":"sardegna-meteolive-auto",
        "filters":{
            "bounding_box": SARDINIA_BOUNDING_BOX.copy(),
            "level":[
                {"code":"1,0,0,0","active":True},
                {"code":"103,2000,0,0","active":True},
                {"code":"103,10000,0,0","active":True}
            ],
            "product":[
                {"code":"B11001","active":True},
                {"code":"B11002","active":True},
                {"code":"B11041","active":True},
                {"code":"B12101","active":True},
                {"code":"B13003","active":True},
                {"code":"B13011","active":True}
            ],
            "timerange":[
                {"code":"1,0,60","active":True},
                {"code":"2,0,3600","active":True},
                {"code":"254,0,0","active":True}
            ]
        },
        "reftime":{"from":iso(start_local),"to":iso(now_local)},
        "only_reliable":True,
        "output_format":"json",
        "dataset_names":["dpcn-sardegna","mnw"]
    }

def normalize_requests(obj):
    if isinstance(obj,list): return obj
    if isinstance(obj,dict):
        for key in ("requests","items","results","data"):
            if isinstance(obj.get(key),list): return obj[key]
    return []

def get_id(obj):
    if not isinstance(obj,dict): return None
    return obj.get("request_id") or obj.get("id") or obj.get("task_id") or obj.get("taskid")

def submit_request(token):
    """Restituisce l'ID immediatamente: deve restare disponibile anche in caso di FAILURE."""
    res=api("POST","/api/data",token,request_body())
    rid=get_id(res)
    if rid is None: raise RuntimeError(f"MeteoHub non ha restituito request_id: {res}")
    print("Richiesta MeteoHub:",rid)
    return rid

def wait_for_request(token,rid):
    """Attende l'esito, senza perdere l'ID necessario alla pulizia."""
    deadline=time.time()+12*60
    last_status=None
    while time.time()<deadline:
        items=normalize_requests(api("GET","/api/requests",token))
        row=next((x for x in items if str(get_id(x))==str(rid)),None)
        if row:
            status=str(row.get("status","")).upper().strip()
            if status!=last_status:
                print("Stato:",status)
                last_status=status
            if status=="SUCCESS":
                filename=row.get("fileoutput") or row.get("file_output") or row.get("filename")
                if not filename: raise RuntimeError("SUCCESS senza fileoutput")
                return filename
            if status in {"FAILURE","FAILED","ERROR","CANCELLED","CANCELED","REJECTED","EXPIRED"}:
                detail=row.get("message") or row.get("error") or row.get("detail") or "nessun dettaglio"
                raise RuntimeError(f"Richiesta MeteoHub {rid} terminata con {status}: {detail}")
        time.sleep(20)
    raise TimeoutError(f"Richiesta MeteoHub {rid} ancora {last_status or 'PENDING'} dopo 12 minuti")

def unpack(raw):
    """Normalise all observation files, including separate networks in a ZIP."""
    if raw.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files=[f for f in z.infolist() if not f.is_dir() and
                   f.filename.lower().endswith((".json",".jsonl",".ndjson",".txt",".gz"))]
            if not files: raise RuntimeError("Archivio MeteoHub vuoto")
            chunks=[z.read(f) for f in files]
    else:
        chunks=[raw]
    unique={}
    for chunk in chunks:
        if chunk.startswith(b"\x1f\x8b"):
            chunk=gzip.decompress(chunk)
        chunk=chunk.removeprefix(b"\xef\xbb\xbf").strip()
        if chunk.startswith(b"[") or (chunk.startswith(b"{") and b"\n" in chunk and not chunk.split(b"\n",1)[0].rstrip().endswith(b"}")):
            try:
                records=json.loads(chunk)
            except ValueError:
                records=None
            if isinstance(records,dict): records=[records]
            if isinstance(records,list):
                for record in records:
                    if isinstance(record,dict):
                        unique[json.dumps(record,sort_keys=True,separators=(",",":")).encode()]=None
                continue
        for line in chunk.splitlines():
            if line.strip().startswith(b"{"):
                unique[line.strip()]=None
    return b"\n".join(unique)

def parse_dt(s): return datetime.fromisoformat(s.replace("Z","+00:00"))

def mval(meta,code,default=None):
    try:return meta.get(code,{}).get("v",default)
    except Exception:return default

def latest(series):
    if not series:return None,None
    dt,v,_,_=max(series,key=lambda x:x[0])
    return v,dt

def is_temperature_2m(level):
    """Accetta soltanto B12101 riferito esplicitamente a 2 m."""
    if isinstance(level, dict):
        level = level.get("code") or level.get("value") or level.get("level")
    if not isinstance(level, (list, tuple)) or len(level) < 2:
        return False
    try:
        return int(level[0]) == 103 and int(level[1]) == 2000
    except (TypeError, ValueError):
        return False

def is_instantaneous(timerange):
    """Esclude medie/accumuli: per temperatura servono solo osservazioni istantanee."""
    if isinstance(timerange, dict):
        timerange = timerange.get("code") or timerange.get("value") or timerange.get("timerange")
    if isinstance(timerange, str):
        timerange = timerange.split(",")
    if not isinstance(timerange, (list, tuple)) or not timerange:
        return False
    try:
        # MeteoHub codifica la misura puntuale con indicator 254, durata zero.
        return int(timerange[0]) == 254 and (len(timerange) < 3 or int(timerange[2]) == 0)
    except (TypeError, ValueError):
        return False


def aggregate(raw, now=None, *, require_complete_rain=False):
    now=now or datetime.now(UTC)
    text=unpack(raw).decode("utf-8",errors="replace")
    rows=[]; max_dt=None
    for line in text.splitlines():
        line=line.strip()
        if not line: continue
        try: rec=json.loads(line)
        except json.JSONDecodeError: continue
        if rec.get("network")!="dpcn-sardegna": continue
        try: dt=parse_dt(rec["date"])
        except Exception: continue
        if dt.tzinfo is None or dt > now + timedelta(minutes=5): continue
        max_dt=dt if max_dt is None or dt>max_dt else max_dt
        rows.append((dt,rec))
    if not rows or max_dt is None: raise RuntimeError("Nessuna osservazione dpcn-sardegna")
    target_day=max_dt.astimezone(ROME).date()
    stations={}
    for dt,rec in rows:
        data=rec.get("data") or []
        if not data: continue
        meta=data[0].get("vars",{})
        name=mval(meta,"B01019"); lat=mval(meta,"B05001"); lon=mval(meta,"B06001"); elev=mval(meta,"B07030")
        if not name or lat is None or lon is None: continue
        key=(str(name),float(lat),float(lon))
        st=stations.setdefault(key,{"name":str(name),"network":"dpcn-sardegna","lat":float(lat),"lon":float(lon),
                                    "elev":float(elev) if elev is not None else None,"series":defaultdict(list)})
        for item in data[1:]:
            for code,obj in (item.get("vars") or {}).items():
                if code not in DESIRED: continue
                try:v=float(obj.get("v"))
                except (TypeError,ValueError):continue
                st["series"][code].append((dt,v,item.get("timerange"),item.get("level")))

    output=[]
    for st in stations.values():
        s=st["series"]
        if not any(s.get(c) for c in DESIRED): continue
        rec={k:st[k] for k in ("name","network","lat","lon","elev")}
        # Non ripiegare sugli altri livelli: può mescolare temperatura al suolo,
        # a 2 m e a 10 m, producendo estremi incompatibili con la stazione.
        ts=[x for x in s.get(V_TEMP,[]) if is_temperature_2m(x[3]) and is_instantaneous(x[2])]
        latest_temp_input=latest(ts)[1]
        day_samples=[x for x in ts if x[0].astimezone(ROME).date()==target_day]
        rejected_nearby=0
        if "serpeddi" in st["name"].casefold():
            # MeteoHub osservazioni non validate: scarta campioni incompatibili
            # con almeno tre stazioni DPCN vicine, riportate alla stessa quota.
            valid=[]
            for sample in day_samples:
                dt0, value0 = sample[0], sample[1]-273.15
                neighbors=[]
                for other in stations.values():
                    if other is st or other.get("network")!="dpcn-sardegna":
                        continue
                    dlat=math.radians(other["lat"]-st["lat"])
                    dlon=math.radians(other["lon"]-st["lon"])
                    a=math.sin(dlat/2)**2+math.cos(math.radians(st["lat"]))*math.cos(math.radians(other["lat"]))*math.sin(dlon/2)**2
                    distance=6371*2*math.asin(min(1,math.sqrt(a)))
                    if distance>35:
                        continue
                    for nd,nv,ntr,nlev in other["series"].get(V_TEMP,[]):
                        if not is_temperature_2m(nlev) or not is_instantaneous(ntr):
                            continue
                        if abs((nd-dt0).total_seconds())>90*60:
                            continue
                        # Stima della temperatura alla quota della stazione bersaglio.
                        adjusted=nv-273.15-0.0065*(st["elev"]-(other["elev"] or 0))
                        neighbors.append((distance,adjusted))
                if len(neighbors)>=3:
                    neighbors.sort(key=lambda p:p[0])
                    local=[value for _,value in neighbors[:7]]
                    local.sort()
                    median=local[len(local)//2]
                    if abs(value0-median)>10.0:
                        rejected_nearby+=1
                        continue
                valid.append(sample)
            day_samples=valid
        ts=[x for x in ts if x[0].astimezone(ROME).date()!=target_day or x in day_samples]
        tk,tk_dt=latest(ts)
        current_is_fresh=(tk_dt is not None and latest_temp_input is not None
                          and (latest_temp_input-tk_dt)<=timedelta(minutes=90))
        rec["temp"]=round(tk-273.15,1) if tk is not None and current_is_fresh else None
        day_temp_samples=[v-273.15 for dt,v,_,_ in day_samples]
        rec["tmin"]=round(min(day_temp_samples),1) if day_temp_samples else None
        rec["tmax"]=round(max(day_temp_samples),1) if day_temp_samples else None
        rec["temperature_quality_note"]=(
            ("Letture recenti escluse perché incoerenti con le stazioni vicine; temperatura attuale non disponibile."
             if not current_is_fresh else "Alcune letture sono state escluse perché incoerenti con le stazioni vicine.")
            if rejected_nearby else None
        )
        # La sorgente BUFR espone B12101 (temperatura campionata), non gli
        # estremi continui del sensore. Registriamo la provenienza come per
        # MeteoNetwork, senza presentarli come valori assoluti strumentali.
        td=day_temp_samples
        rec["extrema_source"]="meteohub_dpcn_sampled" if td else None
        rec["extrema_samples"]=len(day_temp_samples)
        sample_times=sorted({dt for dt,_,_,_ in day_samples})
        max_gap=max(((b-a).total_seconds()/60 for a,b in zip(sample_times,sample_times[1:])),default=None)
        day_start=datetime(target_day.year,target_day.month,target_day.day,tzinfo=ROME)
        start_gap=((sample_times[0]-day_start).total_seconds()/60 if sample_times else None)
        end_gap=((now-sample_times[-1]).total_seconds()/60 if sample_times else None)
        complete_sample_window=(bool(td) and max_gap is not None and max_gap<=30
                                and start_gap is not None and 0<=start_gap<=30
                                and end_gap is not None and 0<=end_gap<=30)
        rec["extrema_coverage"]="sampled_full_window" if complete_sample_window else "partial_or_unverified"
        rec["extrema_max_gap_minutes"]=round(max_gap,1) if max_gap is not None else None
        rec["extrema_start_gap_minutes"]=round(start_gap,1) if start_gap is not None else None
        rec["extrema_end_gap_minutes"]=round(end_gap,1) if end_gap is not None else None
        rec["extrema_rejected_spikes"]=rejected_nearby
        rec["extrema_day"]=str(target_day)
        rh,_=latest(s.get(V_RH,[])); rec["rh"]=round(rh) if rh is not None else None
        ws,_=latest(s.get(V_WSPD,[])); rec["wind_ms"]=round(ws,1) if ws is not None else None; rec["wind_kmh"]=round(ws*3.6,1) if ws is not None else None
        wd,_=latest(s.get(V_WDIR,[])); rec["wind_dir"]=round(wd) if wd is not None else None
        gd=[v for dt,v,_,_ in s.get(V_GUST,[]) if dt.astimezone(ROME).date()==target_day]
        gust_now,_=latest(s.get(V_GUST,[]))
        rec["gust_ms"]=round(gust_now,1) if gust_now is not None else None
        rec["gust_kmh"]=round(gust_now*3.6,1) if gust_now is not None else None
        rec["gust_day_max_kmh"]=round(max(gd)*3.6,1) if gd else None
        rec["gust_day_source"]="meteohub_sampled_B11041" if gd else None
        # B13011 è una quantità sull'intervallo. La richiesta include sia
        # intervalli da 60 s sia da 3600 s: sommarli insieme doppia le piogge.
        # Scegliamo la risoluzione più fine presente, deduplicando per timestamp.
        rain_rows=[]
        for dt,value,timerange,_ in s.get(V_RAIN,[]):
            if dt.astimezone(ROME).date()!=target_day or not isinstance(timerange,(list,tuple)) or len(timerange)<3:
                continue
            try:
                indicator,duration=int(timerange[0]),int(timerange[2])
            except (TypeError,ValueError):
                continue
            if indicator in (1,2) and duration in (60,3600):
                rain_rows.append((dt,value,duration))
        duration=min((entry[2] for entry in rain_rows),default=None)
        rain_by_time={dt:value for dt,value,seconds in rain_rows if seconds==60} if duration==60 else {}
        rain_coverage="partial_or_unverified"
        if not rain_by_time and duration==3600:
            # Non avendo campioni da 60 s, usa le sole finestre orarie intere
            # che terminano dopo la mezzanotte locale; la prima ora resta
            # esplicitamente fuori perché attraversa il confine del giorno.
            hourly={dt:value for dt,value,seconds in rain_rows
                    if seconds==3600 and dt.astimezone(ROME).hour!=0}
            rain_by_time=hourly
            if hourly:
                rain_coverage="hourly_intervals_partial_midnight_boundary"
        rec["rain_today"]=round(sum(rain_by_time.values()),1) if rain_by_time else None
        rec["observation_times"]={code:max(t[0] for t in values).isoformat().replace("+00:00","Z") for code,values in s.items() if values}
        if tk_dt: rec["observation_times"][V_TEMP]=tk_dt.isoformat().replace("+00:00","Z")
        if require_complete_rain and rain_by_time:
            midnight=datetime.combine(target_day,datetime.min.time(),ROME).astimezone(UTC)
            if duration!=60 or min(rain_by_time)>midnight+timedelta(minutes=1) or len(rain_by_time)<(max(rain_by_time)-min(rain_by_time)).total_seconds()/60+1:
                rec["rain_partial_mm"]=rec["rain_today"]
                rec["rain_today"]=None
                rain_coverage="partial_or_unverified"
        latest_rain=max(rain_rows,key=lambda entry:entry[0]) if rain_rows else None
        rec["rain_1m"]=round(latest_rain[1],2) if latest_rain and latest_rain[2]==60 else None
        rec["rain_rate"]=round(latest_rain[1]*(3600/latest_rain[2]),1) if latest_rain else None
        rec["rain_source"]=f"meteohub_interval_sum_{duration}s" if rain_by_time else None
        rain_times=sorted(rain_by_time)
        rain_gap=max(((b-a).total_seconds()/60 for a,b in zip(rain_times,rain_times[1:])),default=None)
        rec["rain_coverage"]=rain_coverage if rain_by_time else "unavailable"
        rec["rain_interval_samples"]=len(rain_by_time)
        rec["rain_max_gap_minutes"]=round(rain_gap,1) if rain_gap is not None else None
        times=[dt for code in DESIRED for dt,*_ in s.get(code,[])]
        last=max(times) if times else None
        rec["last"]=last.isoformat().replace("+00:00","Z") if last else None
        rec["stale_min"]=round((max_dt-last).total_seconds()/60) if last else None
        rec["available"]={"temp":rec["temp"] is not None or bool(td),"rh":bool(s.get(V_RH)),"wind":bool(s.get(V_WSPD)),
                          "wind_dir":bool(s.get(V_WDIR)),"gust":bool(s.get(V_GUST)),"rain":bool(s.get(V_RAIN))}
        output.append(rec)
    output.sort(key=lambda x:x["name"].casefold())
    return {
        "generated_at":max_dt.isoformat().replace("+00:00","Z"),
        "local_day":str(target_day),
        "source":"MeteoHub / dpcn-sardegna",
        "station_count":len(output),
        "variable_counts":{
            "temperature":sum(1 for x in output if x["available"]["temp"]),
            "humidity":sum(1 for x in output if x["available"]["rh"]),
            "wind":sum(1 for x in output if x["available"]["wind"]),
            "gust":sum(1 for x in output if x["available"]["gust"]),
            "rain":sum(1 for x in output if x["available"]["rain"])
        },
        "stations":output
    }

def should_skip_recent_run():
    if str(os.environ.get("FORCE_UPDATE","")).lower() in {"1","true","yes"}:
        return False
    # Il monitor anticipa di un minuto per tenere conto della coda Actions.
    # Un job avviato rapidamente non deve perdere l'intero ciclo successivo.
    now = datetime.now(UTC)
    ages = []
    for path in (OUT, Path("data/meteonetwork.json")):
        try:
            ts = json.loads(path.read_text(encoding="utf-8")).get("checked_at")
            if ts:
                age = (now - parse_dt(ts).astimezone(UTC)).total_seconds()
                if age >= 0:
                    ages.append(age)
        except (OSError, ValueError, TypeError):
            continue
    if not ages:
        return False
    remaining = MIN_RUN_INTERVAL_MIN * 60 - min(ages)
    if remaining > 60:
        print(f"Salto aggiornamento: ultimo controllo {min(ages)/60:.1f} min fa")
        return True
    if remaining > 0:
        print(f"Attendo {remaining:.1f} s per rispettare il limite MeteoHub", flush=True)
        time.sleep(remaining)
    return False


def preserve_missing_stations(result):
    """Non perdere una postazione se oggi MeteoHub non ne pubblica la misura.

    Le righe conservate mantengono l'ultimo timestamp reale; il frontend le
    contrassegna come dati storici, non come misure attuali.
    """
    if not OUT.exists():
        return result
    try:
        previous = json.loads(OUT.read_text(encoding="utf-8"))
        previous_rows = previous.get("stations") or []
        def identifier(row):
            return (str(row.get("network","dpcn-sardegna")),
                    str(row.get("station_id") or row.get("name") or "").casefold(),
                    round(float(row.get("lat")),4),
                    round(float(row.get("lon")),4))
        present = {identifier(row) for row in result["stations"]}
        previous_by_id = {identifier(row): row for row in previous_rows if isinstance(row, dict)}
        local_day = result.get("local_day")
        for row in result["stations"]:
            old = previous_by_id.get(identifier(row))
            if old and old.get("last") and row.get("last") and parse_dt(old["last"])>parse_dt(row["last"]):
                row.update(old)
                continue
            if not old or old.get("extrema_day") != local_day:
                continue
            old_min, old_max = old.get("tmin"), old.get("tmax")
            try: old_min = float(old_min) if old_min is not None else None
            except (TypeError, ValueError): old_min = None
            try: old_max = float(old_max) if old_max is not None else None
            except (TypeError, ValueError): old_max = None
            if old_min is not None:
                row["tmin"] = min(old_min, row["tmin"]) if row.get("tmin") is not None else old_min
            if old_max is not None:
                row["tmax"] = max(old_max, row["tmax"]) if row.get("tmax") is not None else old_max
            if old_min is not None or old_max is not None:
                row["extrema_source"] = "meteohub_dpcn_sampled+retained_same_day"
                row["extrema_coverage"] = "partial_or_unverified"
                row["extrema_samples"] = max(int(old.get("extrema_samples") or 0), int(row.get("extrema_samples") or 0))
            old_gust = old.get("gust_day_max_kmh")
            new_gust = row.get("gust_day_max_kmh")
            try: old_gust = float(old_gust) if old_gust is not None else None
            except (TypeError, ValueError): old_gust = None
            try: new_gust = float(new_gust) if new_gust is not None else None
            except (TypeError, ValueError): new_gust = None
            if old_gust is not None:
                row["gust_day_max_kmh"] = max(old_gust, new_gust) if new_gust is not None else old_gust
                row["gust_day_source"] = "meteohub_sampled_B11041+retained_same_day"
            old_rain = old.get("rain_today")
            new_rain = row.get("rain_today")
            try: old_rain = float(old_rain) if old_rain is not None else None
            except (TypeError, ValueError): old_rain = None
            try: new_rain = float(new_rain) if new_rain is not None else None
            except (TypeError, ValueError): new_rain = None
            if old_rain is not None and row.get("rain_partial_mm") is None:
                row["rain_today"] = max(old_rain, new_rain) if new_rain is not None else old_rain
                row["rain_source"] = "meteohub_interval_sum+retained_same_day"
                row["rain_coverage"] = "partial_or_unverified"
        retained = 0
        for row in previous_rows:
            if not isinstance(row,dict) or not row.get("last"):
                continue
            try:
                k = identifier(row)
                dt = parse_dt(row["last"])
            except (TypeError,ValueError,KeyError):
                continue
            if dt > datetime.now(UTC)+timedelta(minutes=5) or k in present:
                continue
            present.add(k)
            result["stations"].append(row)
            retained += 1
        result["station_count"] = len(result["stations"])
        result["retained_previous_station_count"] = retained
    except (OSError, ValueError, TypeError):
        pass
    return result


def portal_records(payload, previous, now):
    """Adapt the public map's reliable CC BY observations to the BUFR reader."""
    units={V_TEMP:"K", V_RH:"%", V_WSPD:"M/S", V_WDIR:"DEGREE TRUE",
           V_GUST:"M/S", V_RAIN:"KG/M**2"}
    catalog={(round(s["lat"],5),round(s["lon"],5)):s for s in previous["stations"]}
    records=[]
    seen=set()
    for entry in payload["data"]:
        meta=entry["stat"]
        if meta.get("net")!="dpcn-sardegna": continue
        key=(round(meta["lat"],5),round(meta["lon"],5))
        old=catalog.get(key)
        if not old: continue
        fields={k:{"v":v} for k,v in zip(("B01019","B05001","B06001","B07030"),
                (old["name"],old["lat"],old["lon"],old.get("elev")))}
        for product in entry["prod"]:
            code=product["var"]
            if code not in units or payload["descr"].get(code,{}).get("unit")!=units[code]: continue
            level=product.get("lev","")
            expected="1,0,0,0" if code==V_RAIN else ("103,2000,0,0" if code in (V_TEMP,V_RH) else "103,10000,0,0")
            tr=product.get("trange","")
            if level!=expected or tr not in ("254,0,0","1,0,60","1,0,3600","2,0,3600"): continue
            for sample in product["val"]:
                if sample.get("rel")!=1 or sample.get("val") is None: continue
                stamp=parse_dt(sample["ref"])
                if stamp.tzinfo is None: stamp=stamp.replace(tzinfo=UTC)
                stamp=stamp.astimezone(UTC)
                ident=(key,code,tr,stamp)
                if stamp>now+timedelta(minutes=5) or ident in seen or not math.isfinite(float(sample["val"])): continue
                seen.add(ident)
                records.append(json.dumps({"network":"dpcn-sardegna","date":stamp.isoformat(),
                    "data":[{"vars":fields},{"level":list(map(int,level.split(","))),
                    "timerange":list(map(int,tr.split(","))),"vars":{code:{"v":sample["val"]}}}]}))
    return "\n".join(records).encode()


def portal_snapshot(previous, now):
    start=now.astimezone(ROME).replace(hour=0,minute=0,second=0,microsecond=0).astimezone(UTC)
    if now-start<timedelta(hours=3): start-=timedelta(hours=3)
    q=(f"reftime: >={start:%Y-%m-%d %H:%M},<={now:%Y-%m-%d %H:%M};product:"
       +" or ".join(sorted(DESIRED))+";license:CCBY_COMPLIANT;network:dpcn-sardegna")
    path="/api/observations?"+urllib.parse.urlencode({"q":q,"reliabilityCheck":"true"})
    for attempt in range(2):
        try:
            payload=api("GET",path,timeout=45)
            break
        except OSError as exc:
            if attempt or getattr(exc,"code",500)<500: raise
            time.sleep(4)
    result=aggregate(portal_records(payload,previous,now),now,require_complete_rain=True)
    result["source_endpoint"]=BASE+"/api/observations"
    print("DPCN portale",result["variable_counts"],result["generated_at"])
    return result


def select_dpcn(raw, now):
    previous=json.loads(OUT.read_text())
    try:
        result=aggregate(raw,now,require_complete_rain=True)
    except (RuntimeError,ValueError,TypeError,KeyError):
        print("::warning::Zero osservazioni DPCN utilizzabili nell'estrazione")
        result=None
    baseline=parse_dt(previous["generated_at"])
    if (not result or result["variable_counts"]["temperature"]<0.9*len(previous["stations"])
            or parse_dt(result["generated_at"])<=baseline
            or now-parse_dt(result["generated_at"])>timedelta(minutes=45)):
        try:
            alt=portal_snapshot(previous,now)
            if not result:
                result=alt
            else:
                # A partially restored export may contain only a subset of sites.
                by_coord={(r["lat"],r["lon"]):r for r in result["stations"]}
                for row in alt["stations"]:
                    key=(row["lat"],row["lon"])
                    if key not in by_coord or row["last"]>by_coord[key]["last"]:
                        by_coord[key]=row
                result["stations"]=list(by_coord.values())
                result["station_count"]=len(by_coord)
                result["generated_at"]=max(result["generated_at"],alt["generated_at"])
                result["local_day"]=str(parse_dt(result["generated_at"]).astimezone(ROME).date())
                for k,v in [("temperature","temp"),("humidity","rh"),("wind","wind"),("gust","gust"),("rain","rain")]:
                    result["variable_counts"][k]=sum(bool(r["available"].get(v)) for r in by_coord.values())
        except Exception as exc:
            print("::warning::Recupero DPCN portale",type(exc).__name__,getattr(exc,"code",""))
    if not result: raise RuntimeError("DPCN assente")
    if parse_dt(result["generated_at"])<=baseline:
        print("::warning::DPCN non avanza rispetto a",previous["generated_at"])
    if result["station_count"]<len(previous["stations"])*0.9:
        print("::warning::Copertura DPCN parziale",result["station_count"])
    return result


def process_networks(raw, recover=False):
    from update_meteonetwork_hub import aggregate as aggregate_mnw, preserve_previous as preserve_mnw
    checked=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00","Z")
    counts=defaultdict(int)
    print("Formato estrazione", "zip" if raw.startswith(b"PK") else "gzip" if raw.startswith(b"\x1f\x8b") else "testo")
    for line in unpack(raw).splitlines():
        try:
            rec=json.loads(line)
            name=rec.get("network")
            counts[name if name in ("dpcn-sardegna","mnw") else "other"]+=1
        except (ValueError,AttributeError):
            counts["invalid"]+=1
    print("Record nell'estrazione", dict(counts))
    updated=0
    for name, path, parser, preserve, minimum in (
        ("DPCN",OUT,aggregate,preserve_missing_stations,60),
        ("MNW",Path("data/meteonetwork.json"),aggregate_mnw,preserve_mnw,5)):
        try:
            result=preserve(select_dpcn(raw,datetime.now(UTC)) if recover and name=="DPCN" and OUT.exists() else parser(raw))
            if len(result["stations"]) < minimum:
                raise ValueError("copertura insufficiente")
        except (RuntimeError, ValueError, TypeError, KeyError) as exc:
            print(f"::warning::{name} non aggiornabile, orari invariati ({type(exc).__name__})")
            continue
        result["checked_at"]=checked
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
        print(f"{name}: {result['station_count']} stazioni, osservazioni {result['generated_at']}, acquisizione {checked}")
        updated+=1
    if not updated:
        raise RuntimeError("Nessuna rete valida nell'estrazione MeteoHub")

def main():
    if should_skip_recent_run():
        return
    token=login(); rid=None
    try:
        rid=submit_request(token)
        filename=wait_for_request(token,rid)
        print("Download:",filename)
        raw=api("GET","/api/data/"+urllib.parse.quote(str(filename),safe=""),token,timeout=240,parse_json=False)
        if not isinstance(raw,(bytes,bytearray)): raw=json.dumps(raw).encode("utf-8")
        process_networks(bytes(raw),recover=True)
    finally:
        # Eseguito anche su FAILURE, ERROR, timeout o download non riuscito.
        # Il server può comunque inviare l'email prima della cancellazione:
        # la prevenzione delle query vuote è gestita dalla finestra di sicurezza.
        if rid is not None:
            try:
                api("DELETE",f"/api/requests/{urllib.parse.quote(str(rid),safe='')}",token)
                print("Richiesta temporanea eliminata da MeteoHub:",rid)
            except Exception as exc:
                print("ATTENZIONE: impossibile eliminare la richiesta temporanea:",exc,file=sys.stderr)

if __name__=="__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        if not OUT.exists(): raise
        print("::warning::Estrazione fallita, solo recupero DPCN",type(exc).__name__)
        process_networks(b"",recover=True)
