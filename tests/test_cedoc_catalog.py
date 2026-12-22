"""CEDOC parsing, coverage and retention regressions."""
from contextlib import ExitStack
import datetime as dt
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

SPEC = importlib.util.spec_from_file_location(
    "cedoc_collector", Path(__file__).resolve().parents[1] / "scripts" / "update_cedoc.py"
)
cedoc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cedoc)

NOW = dt.datetime(2026, 11, 26, 10, 45, tzinfo=dt.timezone.utc)
STATIONS = ("451800", "426400", "505900")
SENSORS = ("35523", "33147", "38286")


def station(code, sensor, measurement):
    return BeautifulSoup(
        f"""<h2>Pluviometro {code}</h2><table><tr><td>Codice statione</td><td>{code}</td></tr>
        <tr><td>Longitudine (WGS84)</td><td>8.56361</td><td>Latitudine(WGS84)</td><td>39.30139</td></tr></table>
        <a href="/idrografico/sensore/{code}/{sensor}/20207">Pluviometro</a>
        <h3>Rilevamento precipitazioni:</h3><span>{measurement}</span>""", "html.parser"
    )


def daily(code, sensor, measurement="7.00"):
    return BeautifulSoup(
        f"""<table><tr><td>Codice stazione</td><td>{code}</td></tr>
        <tr><td>Codice sensore</td><td>{sensor}</td><td>Tipo</td><td>Pluviometro</td></tr></table>
        <h3>Precipitazioni cumulate giornaliere</h3><table>
        <tr><td>Pioggia cumulata oggi</td><td>{measurement} mm</td></tr></table>
        <h3>Precipitazioni cumulate aggregate</h3><table>
        <tr><td>Pioggia cumulata oggi</td><td>50.00 mm</td></tr></table>""", "html.parser"
    )


def aggregates(code, sensor, today="2.80", three="6.60", four="6.80"):
    return BeautifulSoup(
        f"""<table><tr><td>Codice stazione</td><td>{code}</td></tr>
        <tr><td>Codice sensore</td><td>{sensor}</td><td>Tipo</td><td>Pluviometro</td></tr></table>
        <h3>Precipitazioni cumulate giornaliere</h3><table>
        <tr><td>Pioggia cumulata oggi</td><td>{today} mm</td></tr>
        <tr><td>Pioggia cumulata tre giorni fa</td><td>99 mm</td></tr></table>
        <h3>Precipitazioni cumulate aggregate</h3><table>
        <tr><td>Pioggia cumulata oggi</td><td>{today} mm</td></tr>
        <tr><td>Pioggia cumulata in due giorni</td><td>2.80 mm</td></tr>
        <tr><td>Pioggia cumulata in tre giorni</td><td>{three} mm</td></tr>
        <tr><td>Pioggia cumulata in quattro giorni</td><td>{four} mm</td></tr></table>""", "html.parser")


def continuous(code, sensor, gap=False, reset=False):
    end = dt.datetime(2026, 11, 26, 11, 35)
    start = end - dt.timedelta(hours=97)
    points = []
    for minute in range(97 * 60 + 1):
        when = start + dt.timedelta(minutes=minute)
        age = end - when
        amount = (0.2 if age <= dt.timedelta(hours=95) else 0) + (3.8 if age <= dt.timedelta(hours=71) else 0) + (2.8 if age <= dt.timedelta(hours=47) else 0)
        if gap and minute == 100:
            continue
        if reset and minute == 200:
            amount = 0
        points.append([when.strftime("%Y-%m-%d %H:%M"), round(amount, 2)])
    raw = json.dumps(points, separators=(",", ":"))[1:-1]
    return BeautifulSoup(f"""<table><tr><td>Codice stazione</td><td>{code}</td></tr>
        <tr><td>Codice sensore</td><td>{sensor}</td></tr></table>
        <script>var plot = $.jqplot('chart',[[{raw}]],{{}});</script>""", "html.parser")


def geo(code, value):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [8.56, 39.30]},
            "properties": {"StatNum": int(code), "StatName": "Iglesias",
                           "url": "/idrografico/stazione/" + code, "value": value}}


class FakeClient:
    workers = 2

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def get(self, path, **_):
        self.requested.append(path)
        response = self.pages.get(path)
        if response is None:
            raise requests.ConnectionError("503")
        return response, NOW


class CedocCollectorTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for name in ("OUT", "LAST_VALID", "SITES", "CATALOG"):
            self.stack.enter_context(patch.object(cedoc, name, folder / f"{name}.json"))
        self.stack.enter_context(patch.object(cedoc, "utcnow", return_value=NOW))
        cedoc.write_json(cedoc.CATALOG, {"stations": [
            {"station_id": code, "name": code, "sensor_path": f"/sensore/{code}/{sensor}/20207"}
            for code, sensor in zip(STATIONS, SENSORS)
        ]})
        cedoc.write_json(cedoc.SITES, {"stations": [
            {"station_id": code, "name": code, "lat": 39.3, "lon": 8.56}
            for code in STATIONS
        ]})

    def legacy(self, code, sensor, last, daily_total=8, rolling_total=22):
        return {"station_id": code, "name": code, "lat": 39.3, "lon": 8.56, "last": last,
                "rain_today": daily_total, "rain_48h": rolling_total,
                "source_url": cedoc.BASE + f"/sensore/{code}/{sensor}/20207"}

    def test_partial_run_preserves_old_rows_and_replaces_only_verified_values(self):
        a, b, c = STATIONS
        x, y, _ = SENSORS
        cedoc.write_json(cedoc.LAST_VALID, {"stations": [
            self.legacy(a, x, "2026-11-26T07:00:00Z"),
            self.legacy(b, y, "2026-11-25T22:30:00Z"),
        ]})
        client = FakeClient({
            cedoc.BULK: {"type": "FeatureCollection", "features": [geo(a, "50.6"), geo(a, "50.9")]},
            f"/stazione/{a}": station(a, x, "26-11-2026 10:35 53,8 mm nelle ultime 48 h"),
            f"/sensore/{a}/{x}/20207": daily(a, x),
            f"/stazione/{c}": BeautifulSoup("", "html.parser"),
        })
        report = cedoc.acquire(client)
        self.assertTrue(cedoc.validate(report))
        rows = {row["station_id"]: row for row in report["stations"]}
        self.assertEqual({p for p in client.requested if p.startswith("/stazione/")}, {f"/stazione/{c}" for c in STATIONS})
        self.assertEqual(report["status"], "degraded")
        self.assertIn("2 stazioni con misure su 3", report["warning"])
        self.assertEqual(report["coverage"], {"censused": 3, "succeeded": 1, "failed": 2, "partial": 1,
                                             "updated": 1, "unreachable": 2, "with_value": 2,
                                             "without_value": 1, "fresh": 1, "older": 1})
        self.assertEqual(rows[a]["variables"]["rain_48h"]["value"], 53.8)
        self.assertEqual(rows[a]["last"], "2026-11-26T09:35:00Z")
        self.assertEqual(rows[a]["fetched_at"], "2026-11-26T10:45:00Z")
        self.assertEqual(rows[a]["variables"]["rain_today"]["value"], 7)
        self.assertEqual(rows[b]["variables"]["rain_today"]["status"], "historic")
        self.assertEqual(rows[b]["variables"]["rain_today"]["local_day"], "2026-11-25")
        self.assertEqual(rows[b]["last"], "2026-11-25T22:30:00Z")
        self.assertIsNone(rows[b]["rain_today"])
        self.assertIsNone(rows[c]["variables"]["rain_48h"]["value"])
        self.assertEqual(rows[c]["reading_status"], "invalid")
        self.assertEqual(len(cedoc.data_file(cedoc.SITES)["stations"]), 3)
        before = cedoc.LAST_VALID.read_bytes()
        outage = cedoc.acquire(FakeClient({}))
        self.assertEqual(outage["coverage"]["with_value"], 2)
        self.assertEqual(outage["coverage"]["unreachable"], 3)
        self.assertEqual(before, cedoc.LAST_VALID.read_bytes())

    def test_missing_negative_or_unverifiable_values_never_become_zero(self):
        code, sensor = STATIONS[0], SENSORS[0]
        for text in ("", "n.d.", "26-11-2026 10:35 -1 mm nelle ultime 48 h", "0 mm nelle ultime 48 h"):
            with self.subTest(text=text):
                self.assertIsNone(cedoc.read_station(station(code, sensor, text), code, NOW)[2])
        good = "26/11/2026 10:35:00 – 0,00 mm ultime 48 ore"
        self.assertEqual(cedoc.read_station(station(code, sensor, good), code, NOW)[2]["value"], 0)
        self.assertIsNone(cedoc.read_daily(daily(code, sensor, "n.d."), code, sensor))
        self.assertEqual(cedoc.read_daily(daily(code, sensor, "0"), code, sensor), 0)
        with self.assertRaises(ValueError):
            cedoc.read_daily(daily(code, sensor), code, SENSORS[1])
        self.assertEqual(len(cedoc.bulk_sites({"type": "FeatureCollection", "features": [geo(code, 21), geo(code, 29)]})), 1)

    def test_older_source_page_cannot_replace_last_valid(self):
        code, sensor = STATIONS[0], SENSORS[0]
        cedoc.write_json(cedoc.OUT, {"stations": [self.legacy(code, sensor, "2026-11-26T09:00:00Z")]})
        client = FakeClient({f"/stazione/{code}": station(code, sensor, "26-11-2026 08:35 0 mm nelle ultime 48 h"),
                             f"/sensore/{code}/{sensor}/20207": daily(code, sensor, "0")})
        rows = {row["station_id"]: row for row in cedoc.acquire(client)["stations"]}
        self.assertEqual(rows[code]["last"], "2026-11-26T09:00:00Z")
        self.assertEqual(rows[code]["rain_48h"], 22)
        self.assertTrue(rows[code]["variables"]["rain_48h"]["retained"])

    def test_empty_response_keeps_catalog_coordinates(self):
        report = cedoc.acquire(FakeClient({}))
        self.assertEqual(report["status"], "unavailable")
        self.assertEqual(report["coverage"]["without_value"], 3)
        self.assertEqual(len(cedoc.data_file(cedoc.SITES)["stations"]), 3)
        self.assertFalse(cedoc.LAST_VALID.exists())

    def test_continuous_series_matches_exact_rolling_windows(self):
        code, sensor = STATIONS[0], SENSORS[0]
        expected = cedoc.measure(2.8, dt.datetime(2026, 11, 26, 10, 35, tzinfo=dt.timezone.utc), NOW, cedoc.BASE)
        observed, values = cedoc.read_continuous(continuous(code, sensor), code, sensor, NOW, expected)
        self.assertEqual(cedoc.stamp(observed), "2026-11-26T10:35:00Z")
        self.assertEqual(values, {"rain_3d": 6.6, "rain_4d": 6.8})
        self.assertEqual(cedoc.rolling_metadata("rain_4d", observed)["period_start"], "2026-11-22T10:35:00Z")
        with self.assertRaises(ValueError):
            cedoc.read_continuous(continuous(code, sensor), code, SENSORS[1], NOW, expected)
        # A missing minute inside the 96 h interval does not change the counter.
        self.assertEqual(cedoc.read_continuous(continuous(code, sensor, gap=True),
                                              code, sensor, NOW, expected)[1], values)
        # A counter reset 93 h ago invalidates 96 h but leaves 72 h intact.
        self.assertEqual(cedoc.read_continuous(continuous(code, sensor, reset=True),
                                              code, sensor, NOW, expected)[1], {"rain_3d": 6.6})
        with self.assertRaises(ValueError):
            cedoc.read_continuous(continuous(code, sensor), code, sensor, NOW, {**expected, "value": 0})
        earlier = {**expected, "observed_at": "2026-11-26T10:30:00Z"}
        when, values = cedoc.read_continuous(continuous(code, sensor), code, sensor, NOW, earlier)
        self.assertEqual(cedoc.stamp(when), earlier["observed_at"])
        self.assertEqual(values["rain_4d"], 6.8)
        with self.assertRaises(ValueError):
            cedoc.read_continuous(continuous(code, sensor), code, sensor, NOW, {**expected, "observed_at": "2026-11-26T10:36:00Z"})

    def test_audit_reproduces_rolling_amounts_from_original_counters(self):
        code, sensor = STATIONS[0], SENSORS[0]
        audit = {}
        end, amounts = cedoc.counter_windows(continuous(code, sensor), code, sensor, NOW, audit=audit)
        self.assertEqual(cedoc.parse_iso(audit["end"]), end)
        for hours, amount in [(48, 2.8), (72, 6.6), (96, 6.8)]:
            start = audit["starts"][hours]
            self.assertEqual(end - cedoc.parse_iso(start["at"]), dt.timedelta(hours=hours))
            self.assertAlmostEqual(audit["counter"] - start["counter"], amount)
            self.assertAlmostEqual(amounts[hours], amount)

    def test_counter_boundaries_and_partial_windows(self):
        code, sensor = STATIONS[0], SENSORS[0]
        def counter(points):
            page = continuous(code, sensor)
            raw = json.dumps(points, separators=(",", ":"))
            page.script.string = f"var plot = $.jqplot('chart',[{raw}],{{}});"
            return cedoc.read_continuous(BeautifulSoup(str(page), "html.parser"), code, sensor, NOW)[1]

        points = [["2026-11-22 11:35", 2], ["2026-11-23 11:34", 4],
                  ["2026-11-23 11:36", 4], ["2026-11-24 11:35", 7], ["2026-11-26 11:35", 9]]
        self.assertEqual(counter(points), {"rain_3d": 5, "rain_4d": 7})
        points[2][1] = 5
        self.assertEqual(counter(points), {"rain_4d": 7})
        with self.assertRaises(ValueError):
            counter(points[1:])
        points[3][1] = 12
        with self.assertRaises(ValueError):
            counter(points)
        points[-1][1] = None
        with self.assertRaises(ValueError):
            counter(points)

    def test_sensor_without_station_summary_keeps_its_own_timestamp(self):
        code, sensor = STATIONS[0], SENSORS[0]
        pages = {f"/stazione/{code}": station(code, sensor, "n.d."),
                 f"/elaborazioni/{code}/{sensor}/20207": continuous(code, sensor),
                 f"/sensore/{code}/{sensor}/20207": daily(code, sensor)}
        row = next(r for r in cedoc.acquire(FakeClient(pages))["stations"] if r["station_id"] == code)
        self.assertEqual(row["variables"]["rain_3d"]["observed_at"], "2026-11-26T10:35:00Z")
        self.assertIsNone(row["rain_48h"])
        self.assertEqual(row["rain_4d"], 6.8)

    def test_rolling_windows_survive_outage_and_keep_original_period(self):
        code, sensor = STATIONS[0], SENSORS[0]
        path = f"/sensore/{code}/{sensor}/20207"
        series = f"/elaborazioni/{code}/{sensor}/20207"
        client = FakeClient({f"/stazione/{code}": station(code, sensor, "26-11-2026 11:35 2.8 mm nelle ultime 48 h"),
                             path: daily(code, sensor, "2.8"), series: continuous(code, sensor)})
        report = cedoc.acquire(client)
        self.assertTrue(cedoc.validate(report))
        row = next(r for r in report["stations"] if r["station_id"] == code)
        self.assertEqual(row["variables"]["rain_3d"]["period_start"], "2026-11-23T10:35:00Z")
        self.assertEqual(row["variables"]["rain_4d"]["period_start"], "2026-11-22T10:35:00Z")
        self.assertEqual(row["variables"]["rain_4d"]["value"], 6.8)
        self.assertEqual(client.requested.count(path), 1)
        self.assertEqual(client.requested.count(series), 1)
        outage = cedoc.acquire(FakeClient({}))
        saved = next(r for r in outage["stations"] if r["station_id"] == code)["variables"]["rain_4d"]
        self.assertTrue(saved["retained"])
        self.assertEqual(saved["observed_at"], "2026-11-26T10:35:00Z")
        self.assertEqual(saved["source_url"], cedoc.BASE + series)

    def test_calendar_values_are_never_relabelled_as_rolling(self):
        code, sensor = STATIONS[0], SENSORS[0]
        old = {"stations": [{"station_id": code, "sensor_id": sensor, "variables": {
            "rain_3d": {"value": 10, "observed_at": "2026-11-26T10:35:00Z", "window_kind": "calendar_days",
                        "source_url": cedoc.BASE + f"/sensore/{code}/{sensor}/20207"}}}]}
        self.assertNotIn((code, sensor), cedoc.saved_measurements([old], {code: [sensor]}, NOW))
        before = dt.datetime(2026, 11, 26, 22, 59, tzinfo=dt.timezone.utc)
        after = dt.datetime(2026, 11, 26, 23, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(cedoc.freshness(before, after, False, "rain_today"), "historic")
        self.assertEqual(cedoc.freshness(before, after, False, "rain_3d"), "fresh")
        self.assertEqual(cedoc.rolling_metadata("rain_3d", after)["period_start"], "2026-11-23T23:01:00Z")

    def test_matching_gauge_precedes_other_gauge_and_counts_once(self):
        code, first, second = STATIONS[0], SENSORS[0], "99999"
        page = station(code, first, "26-11-2026 11:30 2.8 mm nelle ultime 48 h")
        page.append(page.new_tag("a", href=f"/idrografico/sensore/{code}/{second}/20207"))
        pages = {f"/stazione/{code}": page}
        for sensor in (first, second):
            series = continuous(code, sensor)
            if sensor == first:
                series = BeautifulSoup(str(series).replace(",6.8]", ",6.9]"), "html.parser")
            pages[f"/elaborazioni/{code}/{sensor}/20207"] = series
            pages[f"/sensore/{code}/{sensor}/20207"] = daily(code, sensor)
        report = cedoc.acquire(FakeClient(pages))
        gauges = [r for r in report["stations"] if r["station_id"] == code and r["sensor_id"]]
        self.assertEqual([r["sensor_id"] for r in gauges], [second, first])
        self.assertEqual([r["rain_4d"] for r in gauges], [6.8, 6.9])
        for r in gauges:
            self.assertEqual(r["variables"]["rain_3d"]["observed_at"], "2026-11-26T10:30:00Z")
        for item in report["rainfall_coverage"].values():
            self.assertEqual(item, {"with_value": 1, "verified": 1, "retained": 0})
        outage = cedoc.acquire(FakeClient({}))
        for item in outage["rainfall_coverage"].values():
            self.assertEqual(item, {"with_value": 1, "verified": 0, "retained": 1})

    def test_retries_only_temporary_outages_after_the_sweep(self):
        code, sensor = STATIONS[0], SENSORS[0]
        path = f"/stazione/{code}"
        class Interrupted(FakeClient):
            def get(self, url, **kwargs):
                if url == path and path not in self.requested:
                    self.requested.append(path)
                    raise requests.Timeout("read timed out")
                return super().get(url, **kwargs)
        client = Interrupted({path: station(code, sensor, "26-11-2026 11:35 2.8 mm nelle ultime 48 h"),
                              f"/elaborazioni/{code}/{sensor}/20207": continuous(code, sensor),
                              f"/sensore/{code}/{sensor}/20207": daily(code, sensor),
                              f"/stazione/{STATIONS[1]}": station(STATIONS[1], SENSORS[1], "n.d."),
                              f"/elaborazioni/{STATIONS[1]}/{SENSORS[1]}/20207": BeautifulSoup("", "html.parser")})
        report = cedoc.acquire(client)
        self.assertEqual(client.requested.count(path), 2)
        self.assertEqual(client.requested.count(f"/stazione/{STATIONS[1]}"), 1)
        self.assertEqual(report["rainfall_coverage"]["rain_4d"]["verified"], 1)

    def test_expired_archives_are_preserved_but_excluded_from_layer_counts(self):
        code, sensor = STATIONS[0], SENSORS[0]
        client = FakeClient({f"/stazione/{code}": station(code, sensor, "26-11-2026 11:35 2.8 mm nelle ultime 48 h"),
                             f"/elaborazioni/{code}/{sensor}/20207": continuous(code, sensor),
                             f"/sensore/{code}/{sensor}/20207": daily(code, sensor)})
        cedoc.acquire(client)
        rows = cedoc.acquire(FakeClient({}))["stations"]
        observed = NOW - dt.timedelta(minutes=10)
        for hours, expected in [(47, [1, 1, 1]), (48, [0, 1, 1]), (72, [0, 0, 1]), (96, [0, 0, 0])]:
            summary = cedoc.rainfall_coverage(rows, observed + dt.timedelta(hours=hours))
            self.assertEqual([summary[k]["with_value"] for k in ("rain_48h", "rain_3d", "rain_4d")], expected)
        self.assertEqual(cedoc.data_file(cedoc.LAST_VALID)["stations"][0]["rain_4d"], 6.8)

    def test_multiple_sensors_use_their_own_series(self):
        code, first, second = STATIONS[0], SENSORS[0], "99999"
        page = station(code, first, "26-11-2026 11:35 2.8 mm nelle ultime 48 h")
        page.append(page.new_tag("a", href=f"/idrografico/sensore/{code}/{second}/20207"))
        pages = {f"/stazione/{code}": page}
        for sensor in (first, second):
            pages[f"/elaborazioni/{code}/{sensor}/20207"] = continuous(code, sensor)
            pages[f"/sensore/{code}/{sensor}/20207"] = daily(code, sensor, "2.8")
        report = cedoc.acquire(FakeClient(pages))
        rows = {r["sensor_id"]: r for r in report["stations"] if r["station_id"] == code}
        for sensor in (first, second):
            self.assertEqual(rows[sensor]["variables"]["rain_3d"]["value"], 6.6)
            self.assertEqual(rows[sensor]["variables"]["rain_3d"]["observed_at_basis"], "sensor_continuous_series")
            self.assertIsNone(rows[sensor]["variables"]["rain_48h"]["value"])



if __name__ == "__main__":
    unittest.main()
