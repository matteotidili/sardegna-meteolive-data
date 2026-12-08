"""MeteoHub extrema recovery and interval-rainfall accounting."""
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('dpcn_extrema', ROOT / 'scripts/update_meteohub.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


def record(when, temp, rain_1m, rain_1h):
    base = {'B01019': {'v': 'Station A'}, 'B05001': {'v': 39.2},
            'B06001': {'v': 9.1}, 'B07030': {'v': 20}}
    data = [{'vars': base},
            {'vars': {'B12101': {'v': 273.15 + temp}}, 'timerange': [254, 0, 0],
             'level': [103, 2000, 0, 0]},
            {'vars': {'B11041': {'v': 4.0}}, 'timerange': [254, 0, 0]},
            {'vars': {'B13011': {'v': rain_1m}}, 'timerange': [1, 0, 60]},
            {'vars': {'B13011': {'v': rain_1h}}, 'timerange': [2, 0, 3600]}]
    return {'network': 'dpcn-sardegna', 'date': when, 'data': data}


class MeteoHubExtremaTests(unittest.TestCase):
    def test_daily_rain_does_not_double_count_overlapping_interval_resolutions(self):
        raw = '\n'.join(json.dumps(item) for item in (
            record('2026-11-09T10:00:00Z', 2, 1, 5),
            record('2026-11-09T11:00:00Z', 8, 2, 7),
        )).encode()
        row = M.aggregate(raw)['stations'][0]
        self.assertEqual(row['rain_today'], 3.0)
        self.assertEqual(row['rain_source'], 'meteohub_interval_sum_60s')
        self.assertEqual(row['gust_day_max_kmh'], 14.4)
        self.assertEqual(row['gust_kmh'], 14.4)
        self.assertEqual((row['tmin'], row['tmax']), (2.0, 8.0))

    def test_daily_temperature_coverage_checks_both_day_edges(self):
        raw = '\n'.join(json.dumps(item) for item in (
            record('2026-11-08T23:05:00Z', 2, 0, 0),
            record('2026-11-08T23:15:00Z', 3, 0, 0),
            record('2026-11-08T23:25:00Z', 4, 0, 0),
        )).encode()
        complete = M.aggregate(raw, now=datetime(2026, 11, 8, 23, 30, tzinfo=timezone.utc))['stations'][0]
        self.assertEqual(complete['extrema_coverage'], 'sampled_full_window')
        self.assertEqual((complete['extrema_start_gap_minutes'], complete['extrema_end_gap_minutes']), (5.0, 5.0))

        partial = M.aggregate(json.dumps(record('2026-11-09T10:00:00Z', 2, 0, 0)).encode(),
                              now=datetime(2026, 11, 9, 10, 5, tzinfo=timezone.utc))['stations'][0]
        self.assertEqual(partial['extrema_coverage'], 'partial_or_unverified')

    def test_same_day_extrema_and_accumulations_survive_incomplete_refresh(self):
        current = M.aggregate(json.dumps(record('2026-11-09T11:00:00Z', 10, 0.1, 1)).encode())
        old = current['stations'][0].copy()
        old.update(tmin=1.7, tmax=12.0, rain_today=8.5, gust_day_max_kmh=40.0,
                   extrema_day='2026-11-09', extrema_samples=42)
        with tempfile.TemporaryDirectory() as temp_dir:
            out = Path(temp_dir) / 'stations.json'
            out.write_text(json.dumps({'stations': [old]}))
            fixed = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
            class Clock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
            with patch.object(M, 'OUT', out), patch.object(M, 'datetime', Clock):
                merged = M.preserve_missing_stations(current)
        row = merged['stations'][0]
        self.assertEqual((row['tmin'], row['tmax']), (1.7, 12.0))
        self.assertEqual(row['rain_today'], 8.5)
        self.assertEqual(row['gust_day_max_kmh'], 40.0)
        self.assertEqual(row['extrema_coverage'], 'partial_or_unverified')


if __name__ == '__main__':
    unittest.main()
