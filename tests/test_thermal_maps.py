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


  def _load_fixture_observations(self, now):
    import json
    import tempfile
    from unittest.mock import patch

    local_day = now.astimezone(build.ROME).date().isoformat()
    recent = (now - dt.timedelta(minutes=12)).isoformat()
    stale = (now - dt.timedelta(hours=3)).isoformat()
    feeds = {
      "dpcn": {"stations": [
        {"name":"Native", "station_id":"native", "lat":39.3, "lon":8.9, "temp":12.0, "last":recent, "tmin":4.0, "tmax":16.0, "extrema_day":local_day, "extrema_source":"provider_reported_daily"},
        {"name":"Sampled", "station_id":"sampled", "lat":40.0, "lon":9.2, "temp":11.0, "last":stale, "tmin":3.0, "tmax":15.0, "extrema_day":local_day, "extrema_source":"sampled_partial"},
        {"name":"Old day", "station_id":"old", "lat":41.0, "lon":9.6, "temp":10.0, "last":recent, "tmin":2.0, "tmax":14.0, "extrema_day":(now - dt.timedelta(days=1)).astimezone(build.ROME).date().isoformat()},
        {"name":"Missing", "station_id":"missing", "lat":39.8, "lon":8.5, "temp":None, "last":None}
      ]},
      "am": {"stations":[{"name":"AM", "icao":"AM01", "lat":39.5, "lon":9.0, "temp":12, "last":recent, "tmin":1, "tmax":20, "extrema_day":local_day}]},
      "ecowitt":{"stations":[]}, "local":{"stations":[]}, "meteonetwork":{"stations":[]}, "meteoproject":{"stations":[]}
    }
    with tempfile.TemporaryDirectory() as root:
      inputs = {}
      for source, payload in feeds.items():
        path = Path(root) / f"{source}.json"
        path.write_text(json.dumps(payload))
        inputs[source] = str(path)
      with patch.dict(build.INPUTS, inputs):
        return build.load_observations(now)

  def test_feed_selection_is_timestamped_and_filters_synop_extrema_and_stale_current(self):
    now=dt.datetime(2026,12,9,19,0,tzinfo=dt.timezone.utc)
    obs,day,sources=self._load_fixture_observations(now)
    self.assertEqual(day,"2026-12-09")
    self.assertEqual(len(obs),3)
    self.assertEqual(len({o["id"] for o in obs}),len(obs))
    self.assertTrue(all(o["observed_at"] for o in obs))
    self.assertTrue(all(not ({"tmin","tmax"}&set(o["values"])) for o in obs if o["source"]=="am"))
    native=next(o for o in obs if o["name"]=="Native")
    sampled=next(o for o in obs if o["name"]=="Sampled")
    self.assertNotIn("temp",sampled["values"])
    self.assertIn("tmin",sampled["values"])

  def test_selected_extrema_are_labeled_by_source_quality(self):
    now=dt.datetime(2026,12,9,19,0,tzinfo=dt.timezone.utc)
    obs,_,_=self._load_fixture_observations(now)
    extrema=[o for o in obs if "tmin" in o["values"] or "tmax" in o["values"]]
    self.assertEqual(len(extrema),2)
    self.assertTrue(all(o["extrema_kind"] in ("strumentale dichiarato dal provider","estremo campionato / copertura parziale") for o in extrema))
    self.assertEqual({o["extrema_kind"] for o in extrema},{"strumentale dichiarato dal provider","estremo campionato / copertura parziale"})

  def test_daily_extrema_roll_over_at_local_midnight(self):
    before=dt.datetime(2026,12,9,22,55,tzinfo=dt.timezone.utc)
    after=dt.datetime(2026,12,9,23,5,tzinfo=dt.timezone.utc)
    obs_before,day_before,_=self._load_fixture_observations(before)
    obs_after,day_after,_=self._load_fixture_observations(after)
    self.assertEqual((day_before,day_after),("2026-12-09","2026-12-10"))
    self.assertTrue(any("tmin" in o["values"] for o in obs_before))
    self.assertFalse(any("tmin" in o["values"] for o in obs_after))

  def test_inconsistent_daily_extreme_is_excluded_without_changing_instant_temperature(self):
    values={"temp":12.3,"tmin":4.0,"tmax":8.3}
    flags=build.filter_inconsistent_extrema(values)
    self.assertEqual(values,{"temp":12.3,"tmin":4.0})
    self.assertEqual(flags,["tmax_below_same_day_instant"])


if __name__ == "__main__":
    unittest.main()
