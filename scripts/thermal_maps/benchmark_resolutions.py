"""Measure grid sampling cost at 1 km / 500 / 250 / 100 m.

This benchmarks query-grid evaluation from the same observation set; it does not
claim that a finer grid improves the effective meteorological resolution.
"""
import json
import resource
import time
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

import build


def run():
    obs,_,_=build.load_observations()
    xy=np.array([[o["x"],o["y"]] for o in obs if "temp" in o["values"]])
    values=np.array([o["values"]["temp"] for o in obs if "temp" in o["values"]])
    dem=np.load(build.TERRAIN);mask=dem["mask"].astype(bool)
    land=np.argwhere(mask);x0=float(dem["x0_m"]);y0=float(dem["y0_m"]);base=int(dem["step_m"])
    tree=cKDTree(xy);results=[]
    for step in (1000,500,250,100):
        factor=base//step
        offsets=(np.arange(factor)+0.5)*step-base/2
        count=0;started=time.perf_counter()
        for start in range(0,len(land),500):
            coarse=land[start:start+500]
            rows,cols=coarse[:,0],coarse[:,1]
            xx=x0+cols*base;yy=y0-rows*base
            X=(xx[:,None,None]+offsets[None,None,:]).repeat(factor,axis=1).reshape(-1)
            Y=(yy[:,None,None]-offsets[None,:,None]).repeat(factor,axis=2).reshape(-1)
            query=np.column_stack([X,Y])
            d,ix=tree.query(query,k=min(12,len(values)))
            if d.ndim==1:d,ix=d[:,None],ix[:,None]
            w=1/np.maximum(d,1)**2;_=(w*values[ix]).sum(axis=1)/w.sum(axis=1)
            count+=len(query)
        elapsed=time.perf_counter()-started
        results.append({"spacing_m":step,"land_cells":count,"idw_query_seconds":round(elapsed,3),"cells_per_second":round(count/max(elapsed,1e-9)),"process_peak_rss_mb":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1)})
    print(json.dumps({"observation_count":len(xy),"results":results},indent=2))


if __name__=="__main__":run()
