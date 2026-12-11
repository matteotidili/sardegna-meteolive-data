"""AROME 0,01°: prodotti derivati da SP1/SP2/SP3 per il Mediterraneo occidentale.

Mappe in WebP RGBA (palette con trasparenza); i dati non validi restano vuoti.
NON attribuire i campi diagnostici del modello a misure radar/satellite.
"""
from __future__ import annotations

import tempfile
import json
from pathlib import Path
import numpy as np
from PIL import Image
from eccodes import codes_grib_new_from_file, codes_release, codes_get, codes_get_values

PALETTE_CONFIG = json.loads((Path(__file__).with_name("arome_palette_config.json")).read_text(encoding="utf-8"))
PALETTE_VERSION = str(PALETTE_CONFIG["palette_version"])
PARAMETERS = PALETTE_CONFIG["parameters"]
SCALES = PALETTE_CONFIG["scales"]
# Keep the legacy Python interface, but source all colors from one versioned JSON.
STOPS = {name: [(item[0], tuple(item[1])) for item in scale.get("stops", [])]
         for name, scale in SCALES.items() if scale.get("mode") == "continuous"}
PHASE_RGB = {int(name): tuple(color) for name, color in PALETTE_CONFIG["phase_colors"].items()}

def _mask_grib_missing_values(values, missing_value):
    """Mask the GRIB sentinel; pressure in Pa can exceed 9998."""
    result = np.asarray(values, dtype=np.float32).copy()
    result[~np.isfinite(result) | (result == np.float32(missing_value))] = np.nan
    return result


def unpack(blob, pack, lead, win):
    keep={
        "SP1":{"2t","2r","10u","10v","max_10efg","max_10nfg"},
        "SP2":{"CAPE_INS","lcc","mcc","hcc","tirf","tsnowp","tgrp"},
        "SP3":set()
    }
    values={}
    r0,r1,c0,c1=win
    with tempfile.TemporaryFile(mode="w+b") as f:
        f.write(blob);f.seek(0)
        while (gid:=codes_grib_new_from_file(f)) is not None:
            try:
                name=str(codes_get(gid,"shortName"))
                if pack=="SP3" and name=="unknown" and (
                        int(codes_get(gid,"parameterCategory"))==5 and
                        int(codes_get(gid,"parameterNumber"))==7):
                    name="sim_ir"
                if name not in keep[pack] and name not in {"sim_refl","sim_ir"}:continue
                if name in values:raise RuntimeError(f"AROME {pack} H+{lead}: {name} duplicate")
                nx,ny=int(codes_get(gid,"Ni")),int(codes_get(gid,"Nj"))
                lon0=float(codes_get(gid,"longitudeOfFirstGridPointInDegrees"))
                lat0=float(codes_get(gid,"latitudeOfFirstGridPointInDegrees"))
                lon0=lon0-360 if lon0>180 else lon0
                if nx!=2801 or ny!=1791 or abs(lon0+12)>.001 or abs(lat0-55.4)>.001:
                    raise RuntimeError(f"Unexpected geometry {name}: {nx}x{ny} {lon0},{lat0}")
                unit=str(codes_get(gid,"units"))
                step=str(codes_get(gid,"stepType"))
                start,end=int(codes_get(gid,"startStep")),int(codes_get(gid,"endStep"))
                if end!=lead:raise RuntimeError(f"Bad lead for {name}: {end}")
                if name in {"tirf","tsnowp","tgrp"} and (start!=0 or step!="accum" or unit!="kg m**-2"):
                    raise RuntimeError(f"Bad accumulation for {name}: {start}-{end}, {unit}")
                if name in {"max_10efg","max_10nfg"} and (step!="max" or start!=lead-1):
                    raise RuntimeError(f"Bad gust period for {name}: {start}-{end}")
                grid=np.asarray(codes_get_values(gid),dtype=np.float32).reshape(ny,nx)[r0:r1,c0:c1].copy()
                grid=_mask_grib_missing_values(grid,codes_get(gid,"missingValue"))
                values[name]=grid
            finally:codes_release(gid)
    required=keep[pack]|({"sim_ir"} if pack=="SP3" else set())
    if set(values)!=required:raise RuntimeError(f"Incomplete {pack} H+{lead}: missing {required-set(values)}")
    return values

def palette_image(value, key):
    if key=="cloud_layers":
        low,mid,high=(np.asarray(x,dtype=np.float32) for x in value)
        valid=np.isfinite(low)&np.isfinite(mid)&np.isfinite(high)
        rgba=np.zeros((*low.shape,4),dtype=np.uint8)
        alpha=SCALES[key]["alpha"]
        # RGB composition: low=red, mid=green, high=blue. This encodes
        # cloud-layer presence, not a physical cloud-top altitude or total.
        rgba[...,0]=np.clip(low,0,100)*2.55
        rgba[...,1]=np.clip(mid,0,100)*2.55
        rgba[...,2]=np.clip(high,0,100)*2.55
        rgba[...,3]=np.where(valid,np.clip(np.maximum.reduce([low,mid,high])*2.1,0,alpha["maximum"]),0).astype(np.uint8)
        return Image.fromarray(rgba,"RGBA")
    v=np.asarray(value,dtype=np.float32)
    valid=np.isfinite(v)
    if key=="phase":
        i=np.nan_to_num(v,nan=0).astype(np.int8)
        rgba=np.zeros((*v.shape,4),dtype=np.uint8)
        for n,c in PHASE_RGB.items():
            rgba[i==n,:3]=c
            rgba[i==n,3]=SCALES["phase"]["alpha"]
        return Image.fromarray(rgba,"RGBA")
    scale=SCALES[key]
    if scale.get("mode")=="discrete":
        classes=scale["intervals"]
        upper=np.asarray([item[1] for item in classes],dtype=np.float32)
        colors=np.asarray([item[2] for item in classes],dtype=np.uint8)
        indices=np.searchsorted(upper,v,side="left")
        rgb=colors[np.clip(indices,0,len(colors)-1)]
        rgb[v<=classes[0][0]]=np.asarray(scale["underflow"],dtype=np.uint8)
        rgb[v>classes[-1][1]]=np.asarray(scale["overflow"],dtype=np.uint8)
        rgba=np.empty((*v.shape,4),dtype=np.uint8)
        rgba[...,:3]=rgb
        minimum=scale.get("transparent_below")
        mask=valid if minimum is None else valid&(v>=minimum)
        rgba[...,3]=np.where(mask,int(scale.get("alpha",210)),0).astype(np.uint8)
        return Image.fromarray(rgba,"RGBA")
    stops=STOPS[key]
    xs=np.array([p[0] for p in stops],dtype=np.float32)
    palette=np.stack([np.interp(np.linspace(xs[0],xs[-1],2048),xs,
       [c[channel] for _,c in stops]).astype(np.uint8) for channel in range(3)],axis=-1)
    normalized=np.nan_to_num(v,nan=xs[0],posinf=xs[-1],neginf=xs[0])
    idx=np.clip(((normalized-xs[0])*(2047/(xs[-1]-xs[0]))).astype(np.int32),0,2047)
    rgba=np.empty((*v.shape,4),dtype=np.uint8)
    rgba[...,:3]=palette[idx]
    minimum=scale.get("transparent_below")
    if minimum is None:mask=valid
    else:mask=valid&(v>=minimum)
    rgba[...,3]=np.where(mask,210,0).astype(np.uint8)
    return Image.fromarray(rgba,"RGBA")

class Renderer:
    def __init__(self,out,run_id=None):
        run_root = Path(out)/"runs"/str(run_id) if run_id else Path(out)
        self.root=run_root/"products"
        self.old={}
        self.running_max=None
        self.running_min=None
        self.running_gust=None
        self.frames=0
        self.bytes=0

    def write(self, name, value, lead):
        if name not in PARAMETERS:
            return
        target=self.root/name/f"h{lead:02d}.webp"
        target.parent.mkdir(parents=True,exist_ok=True)
        # Lossless coding preserves the exact RGB bytes used by the legend.
        palette_image(value,PARAMETERS[name]["scale"]).save(target,"WEBP",quality=100,lossless=True,method=6,exact=True)
        self.bytes+=target.stat().st_size
        self.frames+=1

    def frame(self,lead,sp1,sp2,sp3,previous_sp2,write=True):
        required={"2t","2r","10u","10v","max_10efg","max_10nfg"}
        if set(sp1)!=required:raise RuntimeError("SP1 incomplete")
        temp=sp1["2t"]-273.15
        rh=np.clip(sp1["2r"],1,100)
        u,v=sp1["10u"],sp1["10v"]
        wind=np.hypot(u,v)*3.6
        # SP1 packages currently publish the two official maximum-gust
        # components; the documented FF_RAF is their vector modulus.
        gust=np.hypot(sp1["max_10efg"],sp1["max_10nfg"])*3.6
        self.running_max=np.fmax(self.running_max,temp) if self.running_max is not None else temp.copy()
        self.running_min=np.fmin(self.running_min,temp) if self.running_min is not None else temp.copy()
        self.running_gust=np.fmax(self.running_gust,gust) if self.running_gust is not None else gust.copy()
        gamma=np.log(rh/100)+17.625*temp/(243.04+temp)
        dewpoint=243.04*gamma/(17.625-gamma)
        wchill=(13.12+0.6215*temp-11.37*np.power(np.maximum(wind,0.1),0.16)+
                0.3965*temp*np.power(np.maximum(wind,0.1),0.16))
        wchill=np.where((temp<=10)&(wind>4.8),wchill,np.nan)
        e=6.11*np.exp(5417.7530*(1/273.16-1/(dewpoint+273.15)))
        humidex=temp+0.5555*(e-10)
        humidex=np.where((temp>=20)&(humidex>=25),humidex,np.nan)
        cum_rain=sp2["tirf"]
        cum_snow=sp2["tsnowp"]
        cum_graupel=sp2["tgrp"]
        accum=cum_rain+cum_snow+cum_graupel
        if previous_sp2 is not None:
            pr=np.maximum(0,cum_rain-previous_sp2["tirf"])
            ps=np.maximum(0,cum_snow-previous_sp2["tsnowp"])
            pg=np.maximum(0,cum_graupel-previous_sp2["tgrp"])
        else:
            pr,ps,pg=cum_rain,cum_snow,cum_graupel
        total=pr+ps+pg
        # Categoria diagnostica dalle tre componenti orarie (non classificazione ufficiale Météo-France):
        # 1 pioggia, 2 neve, 3 graupel, 4 mista (nessuna fase >=75%).
        phase=np.where(total>=.2,4,0).astype(np.float32)
        phase=np.where((total>=.2)&(pr>=.75*total),1,phase)
        phase=np.where((total>=.2)&(ps>=.75*total),2,phase)
        phase=np.where((total>=.2)&(pg>=.75*total),3,phase)
        phase=np.where(np.isfinite(total),phase,np.nan)
        # La direzione è meteorologica: provenienza da 0° (N), 90° (E).
        winddir=np.mod(np.degrees(np.arctan2(-u,-v))+360,360)
        winddir=np.where(wind>=1.0,winddir,np.nan)
        products={
            "t2m":temp,"tmaxrun":self.running_max,"tminrun":self.running_min,
            "windchill":wchill,"humidex":humidex,"td2m":dewpoint,"rh2m":sp1["2r"],
            "wind10":wind,"winddir10":winddir,"gust10":gust,"gustmaxrun":self.running_gust,
            "cape":sp2["CAPE_INS"],"cloud_low":sp2["lcc"],
            "cloud_mid":sp2["mcc"],"cloud_high":sp2["hcc"],
            "cloud_layers":(sp2["lcc"],sp2["mcc"],sp2["hcc"]),"rain_acc":accum,
            "rain_liquid_acc":cum_rain,"rain_1h":total,"snow_1h":ps,"graupel_1h":pg,
            "snow_acc":cum_snow,"graupel_acc":cum_graupel,
            "frozen_acc":cum_snow+cum_graupel,"precip_phase":phase,
            "sim_ir":sp3["sim_ir"]-273.15
        }
        if write:
            for name,array in products.items():
                self.write(name,array,lead)
        print(f"Products H+{lead:02d}: {len(PARAMETERS)} WebP; total output {self.bytes/1048576:.1f} MB",flush=True)
        return products

    def manifest(self):
        # Serialize the exact renderer configuration so the frontend never defines a second palette.
        result={}
        for name,p in PARAMETERS.items():
            scale=SCALES[p["scale"]]
            result[name]={**p,
                "mode":scale.get("mode"),
                # Palette provenance belongs to the parameter/product, not just
                # the shared color table. A derived field can reuse a verified
                # LaMMA color scale without becoming a LaMMA-equivalent product.
                "palette_status":p.get("palette_status",scale.get("status")),
                "stops":scale.get("stops",[]),
                "classes":scale.get("intervals",[]),
                "underflow_color":scale.get("underflow"),
                "overflow_color":scale.get("overflow"),
                "scale_metadata":{key:value for key,value in scale.items()
                                  if key not in {"stops","intervals"}},
                "phase_colors":PHASE_RGB if p["scale"]=="phase" else None}
        return result
