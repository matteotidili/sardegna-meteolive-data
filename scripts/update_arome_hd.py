#!/usr/bin/env python3
"""AROME HD 0,01°: raster GeoPNG di precipitazione oraria sul Mediterraneo occidentale.

Fonte ufficiale Météo-France: pacchetti aperti GRIB2, SP2.
I tre campi tirf, tsnowp e tgrp sono accumuli dall'inizio del run (0..lead).
L'accumulo orario è quindi: (tirf+tsnowp+tgrp)[h] - (...)[h-1],
NON il valore diretto della singola scadenza. Unità kg m-2 = mm equivalenti.
Palette fisse e raster cromatici definiti centralmente in scripts/arome_parameters.py.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
from eccodes import codes_get, codes_get_values, codes_grib_new_from_file, codes_release
from arome_parameters import Renderer, unpack, STOPS, PARAMETERS
from arome_numeric import ENCODINGS as NUMERIC_ENCODINGS, NumericRunWriter

BASE = "https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net"
OUT = Path("data/arome")
META = OUT / "forecast.json"
COMPLETE_META = OUT / "forecast-complete.json"
STAGING = OUT / "staging"
SOURCE = "https://www.data.gouv.fr/datasets/paquets-arome-resolution-0-01deg"
# Porzione centro-meridionale del dominio ufficiale EURW1S100.
# 37,5°N è il limite SUD ufficiale: non estendere l'immagine su Algeria/Tunisia.
# Longitudine -12/+16: intercetta l'arrivo delle perturbazioni atlantiche.
BOUNDING = {"west":-12.0, "east":16.0, "south":37.5, "north":47.5}
# Dataset originale EURW1S100; si verifichino sempre i valori effettivi del GRIB.
GRID_LON_0, GRID_LAT_0, GRID_RES = -12.0, 55.4, 0.01
MAX_LEAD = 51  # massimo ufficiale; la corsa pubblicata può essere parziale
FIELDS = ("tirf", "tsnowp", "tgrp")
PALETTE = [
    (0.00,(0,0,0)), (0.10,(125,226,255)), (0.50,(45,153,238)),
    (1.00,(34,187,197)), (2.00,(50,183,101)), (5.00,(224,213,50)),
    (10.0,(242,145,43)), (20.0,(224,61,52)), (40.0,(180,42,160)),
    (80.0,(255,132,232))
]
NUMERIC_DATA_REVISION = 2
NUMERIC_RELEASE_BASE = "https://github.com/matteotidili/sardegna-meteolive-data/releases/download/arome-numeric-{run}-r{revision}"

def iso(date):
    return date.strftime("%Y-%m-%dT%H:%M:%SZ")

def write_json_atomic(path, payload):
    """Publish a validated forecast manifest without exposing a partial JSON file."""
    path=Path(path)
    temporary=path.with_suffix(path.suffix+".tmp")
    temporary.write_text(json.dumps(payload,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    temporary.replace(path)

def url_for(run, lead, pack="SP2"):
    stamp=iso(run)
    return (f"{BASE}/pnt/{stamp}/arome/001/{pack}/"
            f"arome__001__{pack}__{lead:02d}H__{stamp}.grib2")

def head_ok(url, check_size=False):
    try:
        req=urllib.request.Request(url,method="HEAD",headers={"User-Agent":"SardegnaMeteoLive/1.0"})
        with urllib.request.urlopen(req,timeout=18) as res:
            size=int(res.headers.get("Content-Length","0"))
            if res.status!=200:
                return False
            return (8_000_000<size<65_000_000) if check_size else (size==0 or 100_000<size<65_000_000)
    except (urllib.error.HTTPError,TimeoutError,OSError,ValueError) as exc:
        print("Non pronto:",type(exc).__name__,url.rsplit("/",1)[-1],flush=True)
        return False

def available_leads(candidate, start=1, maximum=MAX_LEAD):
    """Scan each lead independently and stop at the first missing dependency."""
    ready=[]
    for lead in range(start,min(MAX_LEAD,maximum)+1):
        for pack in ("SP1","SP2","SP3"):
            if not head_ok(url_for(candidate,lead,pack),pack=="SP2"):
                print("Scadenza non pronta:",iso(candidate),pack,f"H+{lead:02d}",flush=True)
                return ready
        ready.append(lead)
    return ready

def cycle_ready(candidate):
    return all(head_ok(url_for(candidate,1,pack),pack=="SP2") for pack in ("SP1","SP2","SP3"))

def latest_cycle():
    now=dt.datetime.now(dt.timezone.utc)
    start=now.replace(hour=(now.hour//3)*3,minute=0,second=0,microsecond=0)
    for offset in range(0,9):
        candidate=start-dt.timedelta(hours=offset*3)
        if cycle_ready(candidate):
            return candidate
    # Non si possono inventare i GRIB2 mancanti: lasciare pubblicata
    # la precedente previsione completa e riprovare all'ora seguente.
    print("Nessun run AROME completo in SP1/SP2/SP3: mantengo la corsa esistente",flush=True)
    return None

def get_bytes(url):
    for attempt in range(3):
        try:
            req=urllib.request.Request(url,headers={"User-Agent":"SardegnaMeteoLive/1.0"})
            with urllib.request.urlopen(req,timeout=90) as r:
                if r.status!=200:raise RuntimeError(f"HTTP {r.status}")
                blob=r.read(65_000_001)
            if len(blob)>65_000_000 or not blob.startswith(b"GRIB"):
                raise RuntimeError("Fichier GRIB2 non valido")
            return blob
        except Exception as exc:
            print(f"Tentativo {attempt+1} fallito: {exc}",flush=True)
            if attempt==2:raise
            time.sleep(2+attempt*3)

def crop_geometry():
    # Extent raster dei bordi esterni dei pixel, non dei centri cella.
    c0=int(round((BOUNDING["west"]-GRID_LON_0)/GRID_RES))
    c1=int(round((BOUNDING["east"]-GRID_LON_0)/GRID_RES))+1
    r0=int(round((GRID_LAT_0-BOUNDING["north"])/GRID_RES))
    r1=int(round((GRID_LAT_0-BOUNDING["south"])/GRID_RES))+1
    return (r0,r1,c0,c1),[
        [round(GRID_LAT_0-(r1-.5)*GRID_RES,5),round(GRID_LON_0+(c0-.5)*GRID_RES,5)],
        [round(GRID_LAT_0-(r0-.5)*GRID_RES,5),round(GRID_LON_0+(c1-.5)*GRID_RES,5)]
    ]

def decode_sp2(blob, lead, window):
    fields={}
    r0,r1,c0,c1=window
    with tempfile.TemporaryFile(mode="w+b") as handle:
        handle.write(blob);handle.seek(0)
        while (gid:=codes_grib_new_from_file(handle)) is not None:
            try:
                name=str(codes_get(gid,"shortName"))
                if name not in FIELDS:continue
                if name in fields:raise RuntimeError(f"GRIB duplicato {name}")
                unit=str(codes_get(gid,"units"))
                step_type=str(codes_get(gid,"stepType"))
                start,end=int(codes_get(gid,"startStep")),int(codes_get(gid,"endStep"))
                nx,ny=int(codes_get(gid,"Ni")),int(codes_get(gid,"Nj"))
                lon0=float(codes_get(gid,"longitudeOfFirstGridPointInDegrees"))
                lat0=float(codes_get(gid,"latitudeOfFirstGridPointInDegrees"))
                lon0=lon0-360 if lon0>180 else lon0
                dx=float(codes_get(gid,"iDirectionIncrementInDegrees"))
                dy=float(codes_get(gid,"jDirectionIncrementInDegrees"))
                if not (abs(lon0-GRID_LON_0)<.001 and abs(lat0-GRID_LAT_0)<.001
                        and abs(dx-GRID_RES)<.001 and abs(dy-GRID_RES)<.001
                        and nx==2801 and ny==1791
                        and not bool(codes_get(gid,"iScansNegatively"))
                        and not bool(codes_get(gid,"jScansPositively"))
                        and not bool(codes_get(gid,"jPointsAreConsecutive"))):
                    raise RuntimeError(f"Geometria AROME inattesa: {name} {nx}x{ny} {lon0}/{lat0}")
                if step_type!="accum" or start!=0 or end!=lead or unit!="kg m**-2":
                    raise RuntimeError(f"Accumulazione GRIB non valida: {name} {unit} {start}/{end} {step_type}")
                v=np.asarray(codes_get_values(gid),dtype=np.float32).reshape(ny,nx)
                grid=v[r0:r1,c0:c1].copy()
                # ecCodes nel rettangolo esterno restituisce il sentinella 9999, non NaN.
                grid[(~np.isfinite(grid)) | (grid>=9998) | (grid<-0.01)]=np.nan
                # L'area realmente simulata è trapezoidale dentro il GRIB rettangolare.
                # Mantenere le celle non definite trasparenti senza inventare dati.
                valid_fraction=float(np.isfinite(grid).mean())
                if valid_fraction < .05:
                    raise RuntimeError(f"AROME: dominio quasi interamente privo di dati {name}: {valid_fraction:.1%}")
                if name=="tirf":
                    print(f"Copertura valida {name} H+{lead}: {valid_fraction:.1%}",flush=True)
                fields[name]=grid
            finally:
                codes_release(gid)
    if set(fields)!=set(FIELDS):
        raise RuntimeError(f"GRIB incompleto: trovati {sorted(fields)}")
    arr=sum(fields.values())
    # I GRIB originali sono cumulati dal ciclo: non presentare come mm/h.
    return arr

def rgba_from_mm(data):
    valid=np.isfinite(data)&(data>=.10)
    v=np.nan_to_num(data,nan=0,posinf=0,neginf=0)
    rgb=np.stack([np.interp(v,[x for x,_ in PALETTE],[y[i] for _,y in PALETTE])
                  for i in range(3)],axis=-1).astype(np.uint8)
    alpha=np.where(valid,np.interp(v,[0.1,1,5,10,25,80],[110,155,185,210,225,235]),0).astype(np.uint8)
    return np.dstack((rgb,alpha))

def parse_cycle(value):
    """Parse an explicit UTC AROME run identifier and reject non-cycle timestamps."""
    try:
        candidate=dt.datetime.fromisoformat(value.strip().replace("Z","+00:00"))
    except (AttributeError,ValueError) as exc:
        raise ValueError("AROME_RUN_TIME deve essere una data ISO 8601 valida") from exc
    if candidate.tzinfo is None:
        raise ValueError("AROME_RUN_TIME deve includere il fuso orario UTC")
    candidate=candidate.astimezone(dt.timezone.utc)
    if candidate.minute or candidate.second or candidate.microsecond or candidate.hour%3:
        raise ValueError("AROME_RUN_TIME deve identificare una corsa AROME (00Z, 03Z, ..., 21Z)")
    return candidate

def run():
    requested=os.environ.get("AROME_RUN_TIME","").strip()
    existing={}
    current_manifest={}
    complete_manifest={}
    if META.exists():
        current_manifest=json.loads(META.read_text(encoding="utf-8"))
    if COMPLETE_META.exists():
        complete_manifest=json.loads(COMPLETE_META.read_text(encoding="utf-8"))

    if requested:
        cycle=parse_cycle(requested)
        if complete_manifest:
            complete_time=dt.datetime.fromisoformat(str(complete_manifest["run_time"]).replace("Z","+00:00")).astimezone(dt.timezone.utc)
            if cycle<complete_time:
                print("Corsa richiesta precedente all'ultima completa; nessuna sovrascrittura:",iso(cycle),flush=True)
                return

        run_id=iso(cycle).replace("-","").replace(":","").replace("Z","Z")
        STAGING.mkdir(parents=True,exist_ok=True)
        stage_path=STAGING/f"{run_id}.json"

        # Preserve whichever partial manifest is currently in forecast.json
        # before selecting a different cycle. Progress and numeric shards stay
        # addressable per run instead of being lost when a newer cycle appears.
        if current_manifest and current_manifest.get("publication_status")=="partial":
            current_id=str(current_manifest.get("run_time","")).replace("-","").replace(":","").replace("Z","Z")
            current_stage=STAGING/f"{current_id}.json"
            if current_manifest.get("run_time")!=iso(cycle) and not current_stage.exists():
                write_json_atomic(current_stage,current_manifest)

        if current_manifest.get("run_time")==iso(cycle):
            existing=current_manifest
        elif stage_path.exists():
            existing=json.loads(stage_path.read_text(encoding="utf-8"))
        elif complete_manifest.get("run_time")==iso(cycle):
            existing=complete_manifest

        if not cycle_ready(cycle):
            raise RuntimeError(f"La corsa AROME richiesta {iso(cycle)} non ha H+1 completo in SP1/SP2/SP3")
    else:
        cycle=latest_cycle()
        run_id=iso(cycle).replace("-","").replace(":","").replace("Z","Z") if cycle else ""
        stage_path=STAGING/f"{run_id}.json" if run_id else None
        if cycle and current_manifest and current_manifest.get("publication_status")=="partial":
            current_id=str(current_manifest.get("run_time","")).replace("-","").replace(":","").replace("Z","Z")
            current_stage=STAGING/f"{current_id}.json"
            if current_manifest.get("run_time")!=iso(cycle) and not current_stage.exists():
                STAGING.mkdir(parents=True,exist_ok=True)
                write_json_atomic(current_stage,current_manifest)
        if stage_path and stage_path.exists():
            existing=json.loads(stage_path.read_text(encoding="utf-8"))
        elif cycle and current_manifest.get("run_time")==iso(cycle):
            existing=current_manifest
        elif cycle and complete_manifest.get("run_time")==iso(cycle):
            existing=complete_manifest
    if cycle is None:
        # Do not report a green workflow while the published manifest remains stale.
        # Keep the existing forecast intact; fail visibly so the next scheduled check retries.
        raise RuntimeError("Nessun run AROME completo disponibile in SP1/SP2/SP3; catalogo precedente mantenuto")
    print("Run disponibile:",iso(cycle),flush=True)
    if not existing and META.exists():
        try:
            existing=json.loads(META.read_text(encoding="utf-8"))
            if (existing.get("run_time")==iso(cycle)
                and len(existing.get("frames",[]))>=MAX_LEAD
                and existing.get("domain")=="EURW1S100-WesternMediterranean-H51"
                and len(existing.get("parameters",{}))==len(PARAMETERS)
                # Se cambia la palette degli accumuli, rigenerare il ciclo H+51
                # anche quando i GRIB appartengono alla stessa corsa già pubblicata.
                # Confrontiamo le soglie effettive con quelle dei raster, non il solo run_time.
                and existing.get("parameters",{}).get("rain_acc",{}).get("scale")=="precip_total"
                and existing.get("hourly_precip_stops")==[
                    [value,list(color)] for value,color in PALETTE if value>0
                ]
                and existing.get("parameters",{}).get("rain_acc",{}).get("stops")==[
                    [value,list(color)] for value,color in STOPS["precip_total"]
                ]
                and existing.get("numeric_revision")==NUMERIC_DATA_REVISION
                and len(existing.get("numeric_fields",{}))==len(NUMERIC_ENCODINGS)
                and existing.get("publication_status","complete")=="complete"):
                print("Ciclo invariato: nessuna modifica",flush=True)
                return
        except (ValueError,OSError):pass
    existing_leads=[int(frame["lead_hours"]) for frame in existing.get("frames",[])] if existing.get("run_time")==iso(cycle) else []
    next_lead=max(existing_leads,default=0)+1
    requested_through=os.environ.get("AROME_AVAILABLE_THROUGH","").strip()
    maximum=int(requested_through) if requested_through else MAX_LEAD
    if maximum<1 or maximum>MAX_LEAD:
        raise ValueError("AROME_AVAILABLE_THROUGH deve essere compreso tra 1 e 51")
    available=available_leads(cycle,start=next_lead,maximum=maximum)
    leads=[lead for lead in available if lead>=next_lead]
    if not leads:
        print("Nessuna nuova scadenza coerente da elaborare",iso(cycle),flush=True)
        return
    print("Elaborazione incrementale:",iso(cycle),"scadenze",leads,flush=True)
    window,bounds=crop_geometry()
    rows,cols=window[1]-window[0],window[3]-window[2]
    print("Raster:",cols,"x",rows,"bounds",bounds,flush=True)
    run_id=iso(cycle).replace("-","").replace(":","").replace("Z","Z")
    state_dir=Path(os.environ.get("RUNNER_TEMP",tempfile.gettempdir()))/"arome-state"
    state_dir.mkdir(parents=True,exist_ok=True)
    state_path=state_dir/f"{run_id}.npz"
    renderer=Renderer(OUT,run_id)
    previous_components=None
    if existing_leads:
        restored=False
        if state_path.is_file():
            try:
                with np.load(state_path,allow_pickle=False) as state:
                    if int(state["last_lead"])==max(existing_leads):
                        renderer.running_max=state["running_max"].copy()
                        renderer.running_min=state["running_min"].copy()
                        renderer.running_gust=state["running_gust"].copy()
                        previous_components={name:state[name].copy() for name in ("tirf","tsnowp","tgrp")}
                        restored=True
            except (OSError,ValueError,KeyError):
                restored=False
        if not restored:
            print("Checkpoint AROME assente: ricostruisco solo lo stato cumulativo precedente",flush=True)
            for old_lead in existing_leads:
                old_sp2=unpack(get_bytes(url_for(cycle,old_lead)),"SP2",old_lead,window)
                old_sp1=unpack(get_bytes(url_for(cycle,old_lead,"SP1")),"SP1",old_lead,window)
                old_sp3=unpack(get_bytes(url_for(cycle,old_lead,"SP3")),"SP3",old_lead,window)
                renderer.frame(old_lead,old_sp1,old_sp2,old_sp3,previous_components,write=False)
                previous_components=old_sp2
    # L'analisi H0 SP2 ha cumulati pari a zero.
    previous=(sum(previous_components[k] for k in ("tirf","tsnowp","tgrp"))
              if previous_components else np.zeros((rows,cols),dtype=np.float32))
    frames=[]
    OUT.mkdir(parents=True,exist_ok=True)
    shard_id=f"h{leads[0]:02d}-{leads[-1]:02d}"
    numeric_dir=Path(os.environ.get("RUNNER_TEMP",tempfile.gettempdir()))/f"arome-numeric-{run_id}-{shard_id}"
    shutil.rmtree(numeric_dir,ignore_errors=True)
    numeric_grid={
        "west":round(GRID_LON_0+window[2]*GRID_RES,5),
        "east":round(GRID_LON_0+(window[3]-1)*GRID_RES,5),
        "north":round(GRID_LAT_0-window[0]*GRID_RES,5),
        "south":round(GRID_LAT_0-(window[1]-1)*GRID_RES,5),
        "step_degrees":GRID_RES,"width":cols,"height":rows,
        "origin":"northwest","order":"row-major",
        "resolution_degrees":GRID_RES,
        "sampling":"nearest native grid cell; no spatial interpolation",
    }
    numeric=NumericRunWriter(numeric_dir,iso(cycle),shard_id)
    for lead in leads:
        blob=get_bytes(url_for(cycle,lead))
        accumulated=decode_sp2(blob,lead,window)
        sp2=unpack(blob,"SP2",lead,window)
        sp1=unpack(get_bytes(url_for(cycle,lead,"SP1")),"SP1",lead,window)
        sp3=unpack(get_bytes(url_for(cycle,lead,"SP3")),"SP3",lead,window)
        products=renderer.frame(lead,sp1,sp2,sp3,previous_components)
        for key,array in products.items():
            numeric.add(key,array,lead)
        previous_components=sp2
        difference=accumulated-previous
        good=np.isfinite(accumulated)&np.isfinite(previous)
        negatives=int(np.count_nonzero((difference<-.1)&good))
        if negatives>int(difference.size*.01):
            raise RuntimeError(f"Accumulazioni non monotone al lead {lead}: {negatives} celle")
        hourly=np.where(good,np.maximum(difference,0),np.nan)
        numeric.add("precip_1h",hourly,lead)
        filename=f"precip_h{lead:02d}.png"
        run_root=OUT/"runs"/run_id
        run_root.mkdir(parents=True,exist_ok=True)
        Image.fromarray(rgba_from_mm(hourly),"RGBA").save(run_root/filename,optimize=True)
        maximum=float(np.nanmax(hourly))
        frames.append({
            "lead_hours":lead,
            "valid_time":iso(cycle+dt.timedelta(hours=lead)),
            "accumulation_hours":1,
            "image":f"data/arome/runs/{run_id}/{filename}",
            "max_mm":round(maximum,1)
        })
        previous=accumulated
        print("Frame",lead,filename,"max",round(maximum,1),"size",(run_root/filename).stat().st_size,flush=True)
    chunk_tag=f"arome-numeric-{run_id}-{shard_id}"
    release_base=f"https://github.com/matteotidili/sardegna-meteolive-data/releases/download/{chunk_tag}"
    chunk_fields=numeric.finish(release_base,numeric_grid,leads)
    if state_path.exists(): state_path.unlink()
    np.savez_compressed(state_path,last_lead=np.array(leads[-1]),
        running_max=renderer.running_max,running_min=renderer.running_min,running_gust=renderer.running_gust,
        tirf=previous_components["tirf"],tsnowp=previous_components["tsnowp"],tgrp=previous_components["tgrp"])
    prior_fields=existing.get("numeric_fields",{}) if existing.get("run_time")==iso(cycle) else {}
    numeric_fields={}
    for key,chunk in chunk_fields.items():
        prior=prior_fields.get(key,{})
        shard={"url":chunk["url"],"index_url":chunk["index_url"],"frames":chunk["frames"]}
        numeric_fields[key]={**chunk,"shards":[*prior.get("shards",[]),shard],
            "frames":[*prior.get("frames",[]),*chunk["frames"]]}
    base_frames=existing.get("frames",[]) if existing.get("run_time")==iso(cycle) else []
    all_frames=sorted([*base_frames,*frames],key=lambda item:item["lead_hours"])
    complete=bool(all_frames) and [int(f["lead_hours"]) for f in all_frames]==list(range(1,MAX_LEAD+1))
    if existing and existing.get("run_time")!=iso(cycle) and existing.get("publication_status","complete")=="complete":
        write_json_atomic(OUT/"forecast-complete.json",existing)
    meta={
        "model":"AROME-France HD",
        "domain":"EURW1S100-WesternMediterranean-H51",
        "parameters":renderer.manifest(),
        # Palette precisa del raster orario: il frontend non deve inventare
        # soglie o colori indipendenti dai PNG generati dal backend.
        "hourly_precip_stops":[[value,list(color)] for value,color in PALETTE if value>0],
        "product_path_template":f"data/arome/runs/{run_id}/products/{{parameter}}/h{{lead:02d}}.webp",
        "product_count":len(renderer.manifest()),
        "numeric_revision":NUMERIC_DATA_REVISION+1,
        "numeric_schema_version":2,
        "numeric_shard":{"tag":chunk_tag,"leads":leads,"asset_names":sorted([p.name for p in numeric_dir.iterdir() if p.is_file()])},
        "numeric_fields":numeric_fields,
        "numeric_fields_license_note":"Campi numerici derivati dai GRIB2 originali Météo-France. I frame vengono distribuiti come membri gzip indipendenti in asset pubblici GitHub Release; il manifest espone byte range, codifica, unità e quantizzazione.",
        "forecast_horizon_hours":MAX_LEAD,
        "available_horizon_hours":max(int(frame["lead_hours"]) for frame in all_frames),
        "available_leads":[int(frame["lead_hours"]) for frame in all_frames],
        "publication_status":"complete" if complete else "partial",
        "updated_at":iso(dt.datetime.now(dt.timezone.utc)),
        "domain_note":"Copertura effettiva AROME variabile entro la griglia EURW1S100; sud del Mediterraneo non coperto sotto 37,5°N. Celle mancanti trasparenti.",
        "producer":"Météo-France",
        "source":SOURCE,
        "license":"Licence Ouverte / Open Licence 2.0",
        "resolution_degrees":0.01,
        "product":"precipitation_1h",
        "description":"Precipitazioni totali previste (pioggia + neve + graupel), equivalenti in acqua; accumulo dell'ora precedente.",
        "run_time":iso(cycle),
        "generated_at":iso(dt.datetime.now(dt.timezone.utc)),
        "bounds":bounds,
        "frames":all_frames,
    }
    write_json_atomic(META,meta)
    STAGING.mkdir(parents=True,exist_ok=True)
    stage_path=STAGING/f"{run_id}.json"
    if complete:
        write_json_atomic(COMPLETE_META,meta)
        if stage_path.exists():
            stage_path.unlink()
    else:
        write_json_atomic(stage_path,meta)
    print("JSON aggiornato:",META,len(all_frames),"/",MAX_LEAD,"frame; stato",meta["publication_status"],flush=True)

if __name__=="__main__":
    run()
