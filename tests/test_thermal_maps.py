import datetime as dt
import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/thermal_maps"))
import build
from geo import forward, inverse


class ThermalMapTests(unittest.TestCase):
  def test_utm32_round_trip_sardinia(self):
    for lon, lat in [(8.9,39.3),(9.2,40.0),(9.6,41.1)]:
        x,y=forward(lon,lat)
        actual=inverse(x,y)
        self.assertLess(abs(actual[0]-lon),1e-6)
        self.assertLess(abs(actual[1]-lat),1e-6)


  def test_idw_exact_site_and_constant_field(self):
    xy=np.array([[0.,0.],[1000.,0.],[0.,1000.],[1000.,1000.]])
    z=np.array([5.,5.,5.,5.])
    result=build.idw(xy,z,np.array([[0.,0.],[500.,500.]]))
    self.assertTrue(np.allclose(result,[5.,5.]))
    self.assertTrue(np.allclose(build.idw(xy,np.arange(4.),xy[:1]),[0.]))


  def test_ordinary_kriging_keeps_constant_field_stable(self):
    xy=np.array([[0.,0.],[10000.,0.],[0.,10000.],[10000.,10000.],[5000.,5000.]])
    q=np.array([[2000.,3000.],[8000.,9000.]])
    self.assertTrue(np.allclose(build.ordinary_kriging(xy,np.full(5,7.25),q),7.25,atol=1e-5))


  def test_existing_feed_selection_is_timestamped_and_excludes_synop_daily_extrema(self):
    now=dt.datetime(2026,12,9,19,0,tzinfo=dt.timezone.utc)
    obs,day,sources=build.load_observations(now)
    self.assertEqual(day,"2026-12-09")
    self.assertGreater(len(obs),100)
    self.assertEqual(len({o["id"] for o in obs}),len(obs))
    self.assertGreater(sources["dpcn"],50);self.assertGreater(sources["local"],50)
    self.assertTrue(all(o["observed_at"] for o in obs))
    self.assertTrue(all(not ({"tmin","tmax"}&set(o["values"])) for o in obs if o["source"]=="am"))
    self.assertTrue(any(o["source"]=="ecowitt" for o in obs))


  def test_selected_extrema_are_labeled_by_source_quality(self):
    obs,_,_=build.load_observations(dt.datetime(2026,12,9,19,0,tzinfo=dt.timezone.utc))
    extrema=[o for o in obs if "tmin" in o["values"] or "tmax" in o["values"]]
    self.assertTrue(extrema)
    self.assertTrue(all(o["extrema_kind"] in ("strumentale dichiarato dal provider","estremo campionato / copertura parziale") for o in extrema))
    self.assertTrue(any(o["extrema_kind"]=="strumentale dichiarato dal provider" for o in extrema))
    self.assertTrue(any(o["extrema_kind"]=="estremo campionato / copertura parziale" for o in extrema))

  def test_inconsistent_daily_extreme_is_excluded_without_changing_instant_temperature(self):
    obs,_,_=build.load_observations(dt.datetime(2026,12,9,19,0,tzinfo=dt.timezone.utc))
    site=next(o for o in obs if o["source"]=="meteoproject")
    self.assertEqual(site["values"]["temp"],12.3)
    self.assertNotIn("tmax",site["values"])
    self.assertIn("tmax_below_same_day_instant",site["quality_flags"])


if __name__ == "__main__":
    unittest.main()
