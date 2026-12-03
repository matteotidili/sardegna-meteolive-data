"""AROME 0,01°: prodotti derivati da SP1/SP2/SP3 per il Mediterraneo occidentale.

Mappe in WebP RGBA (palette con trasparenza); i dati non validi restano vuoti.
NON attribuire i campi diagnostici del modello a misure radar/satellite.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
import numpy as np
from PIL import Image
from eccodes import codes_grib_new_from_file, codes_release, codes_get, codes_get_values

PARAMETERS = {
    "t2m": {"label":"Temperatura 2 m", "unit":"°C", "group":"Temperature", "scale":"temp"},
    "tmaxrun": {"label":"Temperatura massima a 2 m", "unit":"°C", "group":"Temperature", "scale":"temp"},
    "tminrun": {"label":"Temperatura minima a 2 m", "unit":"°C", "group":"Temperature", "scale":"temp"},
    "windchill": {"label":"Wind chill", "unit":"°C", "group":"Temperature", "scale":"temp"},
    "humidex": {"label":"Humidex", "unit":"indice", "group":"Temperature", "scale":"heat"},
    "td2m": {"label":"Punto di rugiada a 2 m", "unit":"°C", "group":"Temperature", "scale":"temp"},
    "rh2m": {"label":"Umidità relativa 2 m", "unit":"%", "group":"Atmosfera", "scale":"humidity"},
    "wind10": {"label":"Velocità vento 10 m", "unit":"km/h", "group":"Vento", "scale":"wind"},
    "winddir10": {"label":"Direzione di provenienza vento 10 m", "unit":"°", "group":"Vento", "scale":"winddir"},
    "gust10": {"label":"Raffica a 10 m", "unit":"km/h", "group":"Vento", "scale":"gust"},
    "gustmaxrun": {"label":"Raffica massima", "unit":"km/h", "group":"Vento", "scale":"gust"},
    "cape": {"label":"CAPE", "unit":"J/kg", "group":"Instabilità", "scale":"cape"},
    "pressure_sfc": {"label":"Pressione al suolo", "unit":"hPa", "group":"Atmosfera", "scale":"pressure_sfc"},
    "cloud_low": {"label":"Nuvolosità bassa", "unit":"%", "group":"Nuvolosità", "scale":"cloud"},
    "cloud_mid": {"label":"Nuvolosità media", "unit":"%", "group":"Nuvolosità", "scale":"cloud"},
    "cloud_high": {"label":"Nuvolosità alta", "unit":"%", "group":"Nuvolosità", "scale":"cloud"},
    "sim_refl": {"label":"Riflettività simulata", "unit":"dBZ", "group":"Instabilità", "scale":"reflectivity"},
    "rain_acc": {"label":"Precipitazione cumulata", "unit":"mm", "group":"Precipitazioni", "scale":"precip_total"},
    "rain_liquid_acc": {"label":"Pioggia cumulata", "unit":"mm", "group":"Precipitazioni", "scale":"precip_total"},
    "rain_1h": {"label":"Pioggia nell'ora precedente", "unit":"mm", "group":"Precipitazioni", "scale":"precip"},
    "snow_1h": {"label":"Neve nell'ora precedente (acqua equivalente)", "unit":"mm eq.", "group":"Precipitazioni", "scale":"precip"},
    "graupel_1h": {"label":"Graupel nell'ora precedente (acqua equivalente)", "unit":"mm eq.", "group":"Precipitazioni", "scale":"precip"},
    "snow_acc": {"label":"Neve cumulata (equivalente in acqua)", "unit":"mm eq.", "group":"Precipitazioni", "scale":"precip"},
    "graupel_acc": {"label":"Graupel cumulato (equivalente in acqua)", "unit":"mm eq.", "group":"Precipitazioni", "scale":"precip"},
    "frozen_acc": {"label":"Neve + graupel cumulati (acqua equivalente)", "unit":"mm eq.", "group":"Precipitazioni", "scale":"precip"},
    "precip_phase": {"label":"Fase prevalente delle precipitazioni (diagnostica)", "unit":"categoria", "group":"Precipitazioni", "scale":"phase"},
    "sim_ir": {"label":"Infrarosso simulato", "unit":"°C", "group":"Nuvolosità", "scale":"ir"}
}

# Le soglie sono esplicite, non autoadattive tra i frame.
STOPS = {
 # Palette Sardegna MeteoLive: soglie fisiche fisse, condivise da tutti i frame.
 "temp":[(-25,(48,16,90)),(-10,(36,81,184)),(0,(28,153,224)),(5,(34,201,192)),(10,(61,187,114)),(15,(162,207,66)),(20,(240,219,50)),(25,(245,172,50)),(30,(234,100,39)),(35,(221,59,59)),(40,(181,32,58)),(48,(122,30,96))],
 "heat":[(24,(65,180,119)),(28,(213,207,57)),(32,(245,162,42)),(36,(237,106,36)),(42,(207,43,52)),(50,(140,29,85)),(55,(96,28,112))],
 "humidity":[(0,(166,78,56)),(20,(216,142,57)),(40,(232,207,103)),(60,(145,200,152)),(80,(73,169,192)),(100,(63,108,203))],
 "wind":[(0,(44,118,201)),(10,(41,169,214)),(20,(57,191,147)),(30,(134,198,72)),(40,(212,216,59)),(50,(241,190,49)),(65,(245,140,45)),(80,(233,86,49)),(100,(200,47,80)),(120,(133,37,105))],
 "winddir":[(0,(226,58,67)),(90,(247,206,66)),(180,(55,184,127)),(270,(68,129,232)),(360,(226,58,67))],
 "pressure_sfc":[(650,(53,25,117)),(800,(47,67,177)),(900,(45,137,218)),(960,(63,190,191)),(990,(121,207,133)),(1010,(227,220,76)),(1030,(240,142,54)),(1050,(190,48,70))],
 # Raffiche: maggiore separazione cromatica nel range operativo 60–140 km/h.
 "gust":[(0,(44,118,201)),(20,(41,169,214)),(40,(57,191,147)),(60,(212,216,59)),(80,(245,140,45)),(100,(233,86,49)),(120,(200,47,80)),(140,(133,37,105))],
 # CAPE: scala descrittiva dei valori, non una classificazione di severità.
 "cape":[(0,(44,103,190)),(100,(39,177,218)),(250,(47,190,155)),(500,(103,199,92)),(1000,(218,215,58)),(1500,(245,153,46)),(2500,(224,62,54)),(4000,(130,34,134))],
 "cloud":[(0,(117,131,149)),(20,(85,154,205)),(50,(60,128,196)),(75,(177,177,214)),(100,(247,247,255))],
 "reflectivity":[(0,(69,112,185)),(10,(38,176,202)),(20,(59,199,104)),(35,(226,218,49)),(45,(240,131,42)),(55,(218,55,74)),(70,(154,45,185))],
 "precip":[(0.1,(125,226,255)),(0.5,(45,153,238)),(1,(34,187,197)),(2,(50,183,101)),(5,(224,213,50)),(10,(242,145,43)),(20,(224,61,52)),(40,(180,42,160)),(80,(255,132,232))],
 # Solo gli accumuli totali H+1..H+51: non comprimere >80 mm in un unico colore.
 # Progressione fino a 500 mm, soglie esplicite e costanti per confrontare i frame.
 "precip_total":[
   (0.1,(125,226,255)),(0.5,(45,153,238)),(1,(34,187,197)),
   (2,(50,183,101)),(5,(224,213,50)),(10,(242,145,43)),
   (20,(224,61,52)),(40,(180,42,160)),(80,(255,132,232)),
   (120,(142,57,201)),(180,(95,46,161)),(250,(153,52,106)),
   (350,(222,187,204)),(500,(255,255,255))
 ],
 "ir":[(-85,(87,0,143)),(-70,(25,63,206)),(-55,(0,167,255)),(-40,(47,199,165)),(-25,(216,228,71)),(-10,(246,181,50)),(0,(235,99,45)),(10,(174,58,67)),(35,(86,91,102))]
}
PHASE_RGB={1:(30,170,231),2:(245,245,255),3:(235,120,42),4:(197,74,174)}

def _mask_grib_missing_values(values, missing_value):
    """Mask the GRIB sentinel; pressure in Pa can exceed 9998."""
    result = np.asarray(values, dtype=np.float32).copy()
    result[~np.isfinite(result) | (result == np.float32(missing_value))] = np.nan
    return result


def unpack(blob, pack, lead, win):
    keep={
        "SP1":{"2t","2r","10u","10v","max_10efg","max_10nfg"},
        "SP2":{"sp","CAPE_INS","lcc","mcc","hcc","tirf","tsnowp","tgrp"},
        "SP3":set()
    }
    values={}
    r0,r1,c0,c1=win
    with tempfile.TemporaryFile(mode="w+b") as f:
        f.write(blob);f.seek(0)
        while (gid:=codes_grib_new_from_file(f)) is not None:
            try:
                name=str(codes_get(gid,"shortName"))
                if pack=="SP2" and name=="unknown" and (
                        int(codes_get(gid,"parameterCategory"))==16 and
                        int(codes_get(gid,"parameterNumber"))==193):
                    name="sim_refl"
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
    required=keep[pack]|({"sim_refl"} if pack=="SP2" else {"sim_ir"} if pack=="SP3" else set())
    if set(values)!=required:raise RuntimeError(f"Incomplete {pack} H+{lead}: missing {required-set(values)}")
    return values

def palette_image(value, key):
    v=np.asarray(value,dtype=np.float32)
    valid=np.isfinite(v)
    if key=="phase":
        i=np.nan_to_num(v,nan=0).astype(np.int8)
        rgba=np.zeros((*v.shape,4),dtype=np.uint8)
        for n,c in PHASE_RGB.items():
            rgba[i==n,:3]=c
            rgba[i==n,3]=210
        return Image.fromarray(rgba,"RGBA")
    stops=STOPS[key]
    xs=np.array([p[0] for p in stops],dtype=np.float32)
    palette=np.stack([np.interp(np.linspace(xs[0],xs[-1],2048),xs,
       [c[channel] for _,c in stops]).astype(np.uint8) for channel in range(3)],axis=-1)
    normalized=np.nan_to_num(v,nan=xs[0],posinf=xs[-1],neginf=xs[0])
    idx=np.clip(((normalized-xs[0])*(2047/(xs[-1]-xs[0]))).astype(np.int32),0,2047)
    rgba=np.empty((*v.shape,4),dtype=np.uint8)
    rgba[...,:3]=palette[idx]
    minimum={"heat":25,"wind":2,"gust":4,"cape":25,"cloud":10,
       "reflectivity":5,"precip":.1,"precip_total":.1}.get(key,None)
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
        target=self.root/name/f"h{lead:02d}.webp"
        target.parent.mkdir(parents=True,exist_ok=True)
        palette_image(value,PARAMETERS[name]["scale"]).save(target,"WEBP",quality=62,method=2,exact=True)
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
            "cape":sp2["CAPE_INS"],"pressure_sfc":sp2["sp"]/100.0,"cloud_low":sp2["lcc"],
            "cloud_mid":sp2["mcc"],"cloud_high":sp2["hcc"],
            "sim_refl":sp2["sim_refl"],"rain_acc":accum,
            "rain_liquid_acc":cum_rain,"rain_1h":pr,"snow_1h":ps,"graupel_1h":pg,
            "snow_acc":cum_snow,"graupel_acc":cum_graupel,
            "frozen_acc":cum_snow+cum_graupel,"precip_phase":phase,
            "sim_ir":sp3["sim_ir"]-273.15
        }
        if write:
            for name,array in products.items():
                self.write(name,array,lead)
        print(f"Products H+{lead:02d}: {len(products)} WebP; total output {self.bytes/1048576:.1f} MB",flush=True)
        return products

    def manifest(self):
        # La stessa scala dei raster è pubblicata nel JSON per una legenda fedele.
        return {name:{**p,
                     "stops":STOPS.get(p["scale"],[]),
                     "phase_colors":PHASE_RGB if p["scale"]=="phase" else None}
                for name,p in PARAMETERS.items()}
