"""Build and validate observational thermal analyses from committed station feeds.

This program reads the public data snapshots already acquired by the existing
collectors. It does not call observation providers. Grid spacing is 1 km; it is
not a claim of 1 km meteorological resolving power.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import tempfile
import time
import unicodedata
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from scipy.interpolate import LinearNDInterpolator, RBFInterpolator
from scipy.cluster.vq import kmeans2
from scipy.ndimage import distance_transform_edt, uniform_filter
from scipy.spatial import cKDTree, distance
from contourpy import contour_generator

from geo import forward, inverse

ROOT = Path(__file__).resolve().parents[2]
INPUTS = {
    "dpcn": "data/stations.json", "am": "data/am.json", "ecowitt": "data/ecowitt.json",
    "local": "data/local_stations.json", "meteonetwork": "data/meteonetwork.json",
    "meteoproject": "data/meteoproject.json",
}
TERRAIN = ROOT / "config/thermal/terrain_1km.npz"
METHOD_POLICY = ROOT / "config/thermal/method-policy.json"
OUT = ROOT / "data/thermal"
ROME = ZoneInfo("Europe/Rome")
MAX_CURRENT_AGE_MIN = 90
MAX_EXTREMA_AGE_HOURS = 18
STEP_M = 1000
VARIABLES = {"temp": "Temperatura attuale", "tmin": "Minima giornaliera", "tmax": "Massima giornaliera"}


def num(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def timestamp(row):
    value = (row.get("observation_times") or {}).get("B12101") or row.get("last") or row.get("observed_at") or row.get("timestamp")
    if not value:
        return None
    try:
        d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d.replace(tzinfo=dt.timezone.utc) if d.tzinfo is None else d.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def norm_name(s):
    s = unicodedata.normalize("NFKD", str(s or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def filter_inconsistent_extrema(values):
    """Remove only daily extrema that contradict a same-day instant reading."""
    flags = []
    if "temp" in values:
        if "tmin" in values and values["tmin"] > values["temp"] + 0.2:
            values.pop("tmin")
            flags.append("tmin_above_same_day_instant")
        if "tmax" in values and values["tmax"] < values["temp"] - 0.2:
            values.pop("tmax")
            flags.append("tmax_below_same_day_instant")
    if "tmin" in values and "tmax" in values and values["tmin"] > values["tmax"]:
        values.pop("tmin"); values.pop("tmax")
        flags.append("daily_extrema_order_invalid")
    return flags


def load_observations(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    local_day = now.astimezone(ROME).date().isoformat()
    candidates = []
    source_counts = Counter()
    for source, rel in INPUTS.items():
        payload = json.loads((ROOT / rel).read_text())
        for raw in payload.get("stations", []):
            lat, lon, temp = num(raw.get("lat")), num(raw.get("lon")), num(raw.get("temp"))
            observed = timestamp(raw)
            if lat is None or lon is None or not 38.5 <= lat <= 42.0 or not 7.5 <= lon <= 10.5:
                continue
            if not (lat < 40.55 and 8.0 <= lon <= 10.3 or lat >= 40.55 and 8.0 <= lon <= 10.3):
                continue
            age_min = (now - observed).total_seconds() / 60 if observed else 1e9
            if age_min < -5:
                continue  # clocks outside the accepted acquisition tolerance
            values = {}
            quality_flags=[]
            for variable in VARIABLES:
                value = num(raw.get(variable))
                if value is None or not -30 <= value <= 55:
                    continue
                if variable == "temp":
                    if age_min > MAX_CURRENT_AGE_MIN:
                        continue
                elif raw.get("extrema_day") != local_day:
                    continue
                elif age_min > MAX_EXTREMA_AGE_HOURS * 60:
                    continue
                elif variable in ("tmin", "tmax") and source == "am":
                    # SYNOP extrema describe coded intervals, not a local civil day.
                    continue
                values[variable] = value
            # Keep the raw instant while excluding only contradictory extrema.
            quality_flags.extend(filter_inconsistent_extrema(values))
            if not values:
                continue
            extrema_source = str(raw.get("extrema_source") or raw.get("tmin_source") or raw.get("tmax_source") or "")
            native = "provider_reported_daily" in extrema_source or "provider_daily" in extrema_source or "daily+retained" in extrema_source
            candidates.append({
                "id": f"{source}:{raw.get('station_id') or raw.get('icao') or raw.get('name')}",
                "name": str(raw.get("name") or "Stazione"), "source": source,
                "lat": lat, "lon": lon, "x": None, "y": None,
                "sensor_elev": num(raw.get("elev")), "observed_at": observed.isoformat().replace("+00:00", "Z") if observed else None,
                "age_min": round(age_min, 1), "values": values, "extrema_source": extrema_source,
                "extrema_kind": "strumentale dichiarato dal provider" if native else "estremo campionato / copertura parziale",
                "extrema_coverage": raw.get("extrema_coverage"),"quality_flags":quality_flags,
            })
            source_counts[source] += 1
    # Conservative duplicate check: same normalized installation name and <=250 m.
    # Nearby sites with distinct station names remain independent observations.
    unique = []
    by_name = {}
    for obs in sorted(candidates, key=lambda x: (x["name"].casefold(), x["source"])):
        obs["x"], obs["y"] = forward(obs["lon"], obs["lat"])
        key = norm_name(obs["name"])
        dup = next((p for p in by_name.get(key, []) if math.hypot(obs["x"]-p["x"], obs["y"]-p["y"]) <= 250), None)
        if dup:
            dup["duplicate_sources"].append(obs["source"])
            # Retain freshest source record while preserving fields only available in either record.
            keep, extra = (obs, dup) if obs["age_min"] < dup["age_min"] else (dup, obs)
            keep["values"] = {**extra["values"], **keep["values"]}
            keep["duplicate_sources"] = list(set(keep.get("duplicate_sources", []) + extra.get("duplicate_sources", []) + [extra["source"]]))
            if keep is obs:
                unique.remove(dup); unique.append(keep)
                by_name[key].remove(dup); by_name[key].append(keep)
        else:
            obs["duplicate_sources"] = []
            unique.append(obs); by_name.setdefault(key, []).append(obs)
    return unique, local_day, source_counts


def idw(train_xy, train_z, query_xy, power=2, k=12):
    tree = cKDTree(train_xy)
    d, idx = tree.query(query_xy, k=min(k, len(train_xy)))
    if d.ndim == 1:
        d, idx = d[:, None], idx[:, None]
    exact = d[:, 0] < 0.01
    w = 1 / np.maximum(d, 1.0) ** power
    result = np.sum(w * train_z[idx], axis=1) / np.sum(w, axis=1)
    result[exact] = train_z[idx[exact, 0]]
    return result


def regression_kriging(train_xy, train_z, query_xy, train_cov, query_cov, variogram="idw"):
    # Standardized first-order physical/terrain trend, with observed residual field.
    mean = train_cov.mean(axis=0)
    scale = train_cov.std(axis=0)
    scale[scale < 1e-8] = 1
    a = np.column_stack([np.ones(len(train_cov)), (train_cov-mean)/scale])
    b = np.column_stack([np.ones(len(query_cov)), (query_cov-mean)/scale])
    beta = np.linalg.lstsq(a, train_z, rcond=None)[0]
    residual = train_z - a @ beta
    trend = b @ beta
    if variogram == "idw":
        return trend + idw(train_xy, residual, query_xy, power=2, k=12)
    return trend + ordinary_kriging(train_xy, residual, query_xy)


def ordinary_kriging(train_xy, train_z, query_xy):
    n = len(train_z)
    if n < 4:
        return idw(train_xy, train_z, query_xy)
    # Fixed exponential variogram with conservative nugget; parameters are deliberately
    # not refit on each spatial holdout, avoiding a fragile small-sample optimizer.
    dist = distance.cdist(train_xy, train_xy) / 1000
    sill = max(float(np.var(train_z)), 0.05)
    nugget = max(sill * 0.05, 0.01)
    range_km = 70.0
    gamma = nugget + (sill-nugget) * (1 - np.exp(-dist / range_km))
    np.fill_diagonal(gamma, 0)
    system = np.empty((n+1,n+1), dtype=float)
    system[:n,:n] = gamma; system[:n,n] = 1; system[n,:n] = 1; system[n,n] = 0
    system[:n,:n] += np.eye(n)*1e-8
    rhs_dist = distance.cdist(train_xy, query_xy) / 1000
    rhs = np.vstack([nugget + (sill-nugget)*(1-np.exp(-rhs_dist/range_km)), np.ones((1,len(query_xy)))])
    try:
        weights = np.linalg.solve(system, rhs)
        return train_z @ weights[:n]
    except np.linalg.LinAlgError:
        return idw(train_xy, train_z, query_xy)


def metrics(y, pred):
    err = pred-y
    return {"n": int(len(y)), "mae_c": round(float(np.mean(np.abs(err))),3), "rmse_c": round(float(np.sqrt(np.mean(err**2))),3),
        "bias_c": round(float(np.mean(err)),3), "p90_abs_c": round(float(np.percentile(np.abs(err),90)),3)}


def spatial_folds(xy, block_km=30):
    # Deterministic contiguous spatial blocks (Voronoi regions around five
    # geographically distributed centers), unlike a checkerboard split that
    # would leak neighbouring sites into the training fold.
    centers,_=kmeans2(xy,5,minit="++",iter=30,seed=20261209)
    return np.argmin(distance.cdist(xy,centers),axis=1)


def validate_methods(xy, values, dem_elev, tpi, coast_km, observation_names=None):
    folds = spatial_folds(xy)
    output = {}
    for variable, y in values.items():
        valid = np.isfinite(y)
        if valid.sum() < 12:
            output[variable] = {"n": int(valid.sum()), "not_enough_for_comparison": True}
            continue
        pts, obs = xy[valid], y[valid]
        cov = np.column_stack([dem_elev[valid], tpi[valid], pts[:,0]/1000, pts[:,1]/1000])
        predictions = {name: np.full(len(obs), np.nan) for name in ("idw", "triangulated_linear", "ordinary_kriging", "regression_kriging_idw", "regression_kriging_ordinary")}
        for fold in sorted(set(spatial_folds(pts))):
            test = spatial_folds(pts) == fold
            train = ~test
            if train.any() and test.any():
                # Exclude a 30 km spatial buffer around each held-out block.
                test_dist=distance.cdist(pts[train],pts[test])
                train_indices=np.flatnonzero(train)
                train[train_indices[test_dist.min(axis=1)<30_000]]=False
            if test.sum() == 0 or train.sum() < 6: continue
            q = pts[test]
            predictions["idw"][test] = idw(pts[train],obs[train],q)
            try:
                predictions["triangulated_linear"][test] = LinearNDInterpolator(pts[train],obs[train],fill_value=np.nan)(q)
            except Exception:
                pass
            nan = ~np.isfinite(predictions["triangulated_linear"][test])
            if np.any(nan): predictions["triangulated_linear"][np.flatnonzero(test)[nan]] = idw(pts[train],obs[train],q[nan])
            predictions["ordinary_kriging"][test] = ordinary_kriging(pts[train],obs[train],q)
            predictions["regression_kriging_idw"][test] = regression_kriging(pts[train],obs[train],q,cov[train],cov[test])
            predictions["regression_kriging_ordinary"][test] = regression_kriging(pts[train],obs[train],q,cov[train],cov[test],"kriging")
        scores = {name: metrics(obs[np.isfinite(p)],p[np.isfinite(p)]) for name,p in predictions.items() if np.isfinite(p).sum()}
        altitude_bins = {}
        subsets=[("pianura_<200m",dem_elev[valid]<200),("collina_200-600m",(dem_elev[valid]>=200)&(dem_elev[valid]<600)),
                 ("montagna_>=600m",dem_elev[valid]>=600),("costiera_<15km",coast_km[valid]<15),
                 ("interno_>=15km",coast_km[valid]>=15),("fondovalle_TPI<=-20m",tpi[valid]<=-20)]
        for label, selection in subsets:
            if selection.sum() >= 4:
                subset_scores={}
                for method,pred in predictions.items():
                    p=pred[selection]; ok=np.isfinite(p)
                    if ok.any(): subset_scores[method]=metrics(obs[selection][ok],p[ok])
                altitude_bins[label]=subset_scores
        case_studies={}
        original_indices=np.flatnonzero(valid)
        original_to_cv={int(original):cv for cv,original in enumerate(original_indices)}
        for i,name in enumerate(observation_names or []):
            if i not in original_to_cv or "bau mandara" not in str(name).casefold(): continue
            oi=original_to_cv[i];case_studies[str(name)]={"observed_c":round(float(obs[oi]),1),"spatial_block_predictions":{method:round(float(pred[oi]),2) for method,pred in predictions.items() if np.isfinite(pred[oi])}}
        output[variable] = {"spatial_block_cv_30km": scores, "spatial_block_cv_by_terrain": altitude_bins,
                            "idw_leave_one_out": metrics(obs,idw_loo(pts,obs)),"cold_pool_case_studies":case_studies}
    return output


def idw_loo(xy, y):
    d = distance.cdist(xy,xy)
    np.fill_diagonal(d,np.inf)
    k=min(12,len(y)-1)
    idx=np.argpartition(d,k,axis=1)[:,:k]
    ds=np.take_along_axis(d,idx,axis=1)
    w=1/np.maximum(ds,1.0)**2
    return np.sum(w*y[idx],axis=1)/np.sum(w,axis=1)


def main():
    started=time.perf_counter()
    now=dt.datetime.now(dt.timezone.utc)
    observations, local_day, source_counts=load_observations(now)
    if len(observations)<12:
        raise RuntimeError(f"Not enough current observations: {len(observations)}")
    raw_hash=hashlib.sha256()
    raw_hash.update(local_day.encode())
    # Staleness can change without a new feed; only refresh the product when an
    # observation crosses a 30-minute age bucket, then retain it between updates.
    stable_rows=[{k:o[k] for k in ("id","name","source","lat","lon","sensor_elev","observed_at","values","extrema_source","extrema_coverage","quality_flags")} | {"age_bucket_30m":int(o["age_min"]//30)} for o in observations]
    raw_hash.update(json.dumps(stable_rows,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())
    raw_hash.update(Path(__file__).read_bytes())
    raw_hash.update((ROOT/"scripts/thermal_maps/geo.py").read_bytes())
    raw_hash.update(TERRAIN.read_bytes())
    raw_hash.update(METHOD_POLICY.read_bytes())
    sig=raw_hash.hexdigest()
    old_meta=OUT/"latest.json"
    if old_meta.exists():
        try:
            if json.loads(old_meta.read_text()).get("source_signature")==sig:
                print("unchanged input observations; keeping last valid thermal analysis")
                return
        except (ValueError, OSError):
            pass
    terrain=np.load(TERRAIN)
    elev=terrain["elevation_m"].astype(float); mask=terrain["mask"].astype(bool)
    x0,y0,step=float(terrain["x0_m"]),float(terrain["y0_m"]),int(terrain["step_m"])
    ny,nx=elev.shape
    xs=x0+np.arange(nx)*step; ys=y0-np.arange(ny)*step
    X,Y=np.meshgrid(xs,ys)
    grid_xy=np.column_stack([X[mask],Y[mask]])
    grid_elev=elev[mask]
    # Multi-scale topographic position: local elevation relative to 3 km neighbourhood.
    valid_elev=np.where(mask,elev,0)
    den=uniform_filter(mask.astype(float),size=7,mode="nearest")
    smooth=uniform_filter(valid_elev,size=7,mode="nearest")/np.maximum(den,0.05)
    tpi=(elev-smooth)[mask]
    coast_km=distance_transform_edt(mask==0)[mask]
    obs_xy=np.array([[o["x"],o["y"]] for o in observations])
    tree=cKDTree(grid_xy)
    _,obs_cells=tree.query(obs_xy)
    obs_dem=grid_elev[obs_cells]
    obs_tpi=tpi[obs_cells]
    for i,(observation,terrain_elevation) in enumerate(zip(observations,obs_dem)):
        observation["dem_elevation_m"]=round(float(terrain_elevation),1)
        observation["sensor_dem_difference_m"]=round(observation["sensor_elev"]-float(terrain_elevation),1) if observation["sensor_elev"] is not None else None
        observation["tpi_3km_m"]=round(float(obs_tpi[i]),1)
    available={v:np.array([o["values"].get(v,np.nan) for o in observations],dtype=float) for v in VARIABLES}
    # Pixel distances approximate shoreline proximity at this 1 km support scale.
    validation=validate_methods(obs_xy,available,obs_dem,obs_tpi,coast_km[obs_cells],[o["name"] for o in observations])
    method_policy=json.loads(METHOD_POLICY.read_text())
    selected={}
    for variable, report in validation.items():
        scores=report.get("spatial_block_cv_30km",{})
        proposed=method_policy.get("selection",{}).get(variable)
        selected[variable]=proposed if proposed in scores else min(scores,key=lambda k:scores[k]["mae_c"]) if scores else "idw"
    field_arrays={}
    coverage_arrays={}
    for variable,vals in available.items():
        good=np.isfinite(vals)
        if good.sum()<4:
            field=np.full(len(grid_xy),np.nan,dtype=np.float32)
        else:
            method=selected[variable]
            if method == "ordinary_kriging":
                field=ordinary_kriging(obs_xy[good],vals[good],grid_xy)
            elif method in ("regression_kriging_idw","regression_kriging_ordinary"):
                c=np.column_stack([obs_dem[good],obs_tpi[good],obs_xy[good,0]/1000,obs_xy[good,1]/1000])
                q=np.column_stack([grid_elev,tpi,grid_xy[:,0]/1000,grid_xy[:,1]/1000])
                field=regression_kriging(obs_xy[good],vals[good],grid_xy,c,q,"kriging" if method.endswith("ordinary") else "idw")
            elif method=="triangulated_linear":
                field=LinearNDInterpolator(obs_xy[good],vals[good],fill_value=np.nan)(grid_xy)
                missing=~np.isfinite(field)
                field[missing]=idw(obs_xy[good],vals[good],grid_xy[missing])
            else:
                field=idw(obs_xy[good],vals[good],grid_xy)
        field=np.asarray(field,dtype=np.float32)
        # Do not let extrapolation create implausible extremes; clamp only to observed +/- 5 C.
        if np.isfinite(vals).any():
            field=np.clip(field,float(np.nanmin(vals))-5,float(np.nanmax(vals))+5)
        field_arrays[variable]=field
        # Confidence is explicitly a support indicator, not a calibrated probability.
        d,nearest_idx=cKDTree(obs_xy[good]).query(grid_xy,k=1) if good.sum() else (np.full(len(grid_xy),np.inf),None)
        local_count=cKDTree(obs_xy[good]).query_ball_point(grid_xy,r=30000,return_length=True) if good.sum() else np.zeros(len(grid_xy))
        freshness=np.mean([o["age_min"] for o,ok in zip(observations,good) if ok]) if good.any() else 180
        height_difference=np.abs(grid_elev-obs_dem[good][nearest_idx]) if good.sum() else np.full(len(grid_xy),1000)
        quality=1.0
        if variable!="temp" and good.any():
            quality=np.mean([1.0 if o["extrema_kind"]=="strumentale dichiarato dal provider" else 0.7 for o,ok in zip(observations,good) if ok])
        score=np.clip(100*np.exp(-d/50000)*(1-np.exp(-np.asarray(local_count)/3))*np.exp(-freshness/360)*np.exp(-height_difference/900)*quality,0,100)
        coverage_arrays[variable]=score.astype(np.uint8)
    # Numerical isolines from the gridded field, never from the rendered palette.
    contours={}
    for variable,field in field_arrays.items():
        z=np.full((ny,nx),np.nan,dtype=float); z[mask]=field
        contours[variable]={}
        for interval in (0.5,1.0,2.0):
            low=math.floor(float(np.nanmin(field))/interval)*interval
            high=math.ceil(float(np.nanmax(field))/interval)*interval
            levels=np.arange(low,high+interval*.5,interval)
            cg=contour_generator(x=xs,y=ys,z=np.ma.masked_invalid(z),corner_mask=False)
            features=[]
            for level in levels:
                for line in cg.lines(float(level)):
                    if len(line)<3: continue
                    line_length=float(np.hypot(np.diff(line[:,0]),np.diff(line[:,1])).sum())
                    coords=[]
                    for xx,yy in line[::max(1,len(line)//400)]:
                        lon,lat=inverse(float(xx),float(yy)); coords.append([round(lon,5),round(lat,5)])
                    if len(coords)>=2:
                        features.append({"type":"Feature","properties":{"value_c":round(float(level),1),"label":line_length>=25000},"geometry":{"type":"LineString","coordinates":coords}})
            contours[variable][str(interval)]={"type":"FeatureCollection","features":features}
    # Per-observation usable distances and method metadata for the point query panel.
    latest_ref=max(o["observed_at"] for o in observations if o["observed_at"])
    metadata={"schema":1,"generated_at":now.isoformat().replace("+00:00","Z"),"reference_time":latest_ref,
        "local_day_europe_rome":local_day,"crs":"EPSG:32632","grid_spacing_m":STEP_M,"shape":[ny,nx],
        "x0_center_m":x0,"y0_center_m":y0,"y_step_m":-step,"mask":"Sardegna + isole minori from regional boundary; sea excluded",
        "source_signature":sig,"sources":dict(source_counts),"observation_count":len(observations),
        "methods_selected":selected,"day_best_methods":{v:min(r["spatial_block_cv_30km"],key=lambda k:r["spatial_block_cv_30km"][k]["mae_c"]) for v,r in validation.items() if r.get("spatial_block_cv_30km")},
        "method_policy":method_policy,"validation":validation,"uncertainty":"0-100 support index from nearest-site distance, local density, elevation difference, extrema provenance and observation age; not calibrated probability",
        "data_limitations":["1 km grid spacing is not effective meteorological resolution.","Current temperature only uses samples <=90 min old.","Daily extrema require the current Europe/Rome day; AM interval-coded SYNOP extrema are excluded.","Extreme sources are tagged native/provider-reported or sampled/partial; the latter are not absolute instrument extrema.","Single-day spatial cross-validation does not establish performance across weather regimes."],
        "observations":[{k:o[k] for k in ("id","name","source","lat","lon","sensor_elev","dem_elevation_m","sensor_dem_difference_m","tpi_3km_m","observed_at","age_min","values","extrema_source","extrema_kind","extrema_coverage","quality_flags","duplicate_sources")} for o in observations],
        "terrain":{"source":"Mapterhorn Terrarium tiles, based primarily on Copernicus DEM GLO-30","source_url":"https://mapterhorn.com/attribution","grid_spacing_m":1000,"license_note":"Copernicus DEM use disclaimer: The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30."}}
    # Binary payload: three int16 centi-degree arrays, three uint8 support arrays, then int16 DEM.
    payload=bytearray()
    for variable in VARIABLES:
        field=np.full((ny,nx),-32768,dtype="<i2")
        field[mask]=np.clip(np.rint(field_arrays[variable]*100),-32767,32767).astype("<i2")
        payload.extend(field.tobytes())
    for variable in VARIABLES:
        layer=np.zeros((ny,nx),dtype=np.uint8); layer[mask]=coverage_arrays[variable]; payload.extend(layer.tobytes())
    terr=np.full((ny,nx),-32768,dtype="<i2"); terr[mask]=np.clip(np.rint(elev[mask]),-32767,32767).astype("<i2"); payload.extend(terr.tobytes())
    metadata["binary_layout"]={"file":"latest.bin","byte_order":"little-endian","bands":["temp_i16_centi_c","tmin_i16_centi_c","tmax_i16_centi_c","temp_support_u8","tmin_support_u8","tmax_support_u8","terrain_i16_m"],"mask_value_i16":-32768}
    OUT.mkdir(parents=True,exist_ok=True)
    # Replace the numerical file before metadata; clients treat metadata as commit marker.
    with tempfile.NamedTemporaryFile(dir=OUT,delete=False) as f:
        f.write(payload); tmpbin=f.name
    os.replace(tmpbin,OUT/"latest.bin")
    for variable,intervals in contours.items():
        for interval,geojson in intervals.items():
            with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=OUT,delete=False) as f:
                json.dump(geojson,f,separators=(",",":")); tmpcontour=f.name
            os.replace(tmpcontour,OUT/f"{variable}_contours_{interval.replace('.','p')}.geojson")
    metadata["contours"]={v:{interval:f"data/thermal/{v}_contours_{interval.replace('.','p')}.geojson" for interval in parts} for v,parts in contours.items()}
    metadata["elapsed_seconds"]=round(time.perf_counter()-started,2)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=OUT,delete=False) as f:
        json.dump(metadata,f,separators=(",",":"),ensure_ascii=False); f.write("\n"); tmpjson=f.name
    os.replace(tmpjson,OUT/"latest.json")
    print(json.dumps({"generated_at":metadata["generated_at"],"observations":len(observations),"sources":source_counts,"selected":selected,"elapsed_seconds":metadata["elapsed_seconds"]}))


if __name__ == "__main__":
    main()
