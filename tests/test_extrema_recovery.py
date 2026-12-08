"""Daily extrema and recovery windows must preserve source time semantics."""
import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('ecowitt_extrema', ROOT / 'scripts/update_ecowitt.py')
E = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(E)


def history(values, unit='°C'):
    return {'unit': unit, 'list': {str(int(dt.timestamp())): str(value) for dt, value in values}}


class EcowittHistoryTests(unittest.TestCase):
    def test_reference_minimum_is_read_from_same_day_five_minute_history(self):
        now = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
        payload = {
            'outdoor': {'temperature': history([
                (datetime(2026, 12, 7, 23, 5, tzinfo=timezone.utc), 1.7),
                (datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc), 8.0),
                (datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc), 10.5),
            ]), 'temperature_low': history([
                (datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc), 7.0),
            ]), 'temperature_high': history([
                (datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc), 15.0),
            ])},
            'wind': {'wind_gust': history([
                (datetime(2026, 12, 7, 23, 5, tzinfo=timezone.utc), 1.0),
                (datetime(2026, 12, 8, 9, 55, tzinfo=timezone.utc), 5.0),
            ], 'm/s')},
        }
        with patch.object(E, 'get', return_value=payload) as request:
            result = E.daily_temperature_extremes({'application_key': 'x', 'api_key': 'y'}, {'mac': 'test'}, now.timestamp())
        self.assertEqual((result[0], result[1]), (1.7, 10.5))
        self.assertEqual(result[2], 3)
        self.assertEqual(result[3]['sample_min_at_utc'], '2026-12-07T23:05:00Z')
        self.assertEqual(result[3]['sample_max_at_utc'], '2026-12-08T10:00:00Z')
        self.assertEqual(result[3]['temperature_low_high_ignored'], 'outdoor_dew_point_extrema')
        self.assertEqual(result[3]['gust_day_max_kmh'], 18.0)
        self.assertEqual(result[3]['gust_samples'], 2)
        self.assertEqual(request.call_args.kwargs['call_back'], 'outdoor,wind')
        self.assertEqual(request.call_args.kwargs['wind_speed_unitid'], 6)
        self.assertEqual(request.call_args.kwargs['start_date'], '2026-12-07 23:00:00')

    def test_daily_extrema_merge_is_monotonic_and_local_day_scoped(self):
        obs = {'temp': 10.5, 'last': '2026-12-08T10:00:00Z'}
        old = {'extrema_day': '2026-12-08', 'tmin': 1.7, 'tmax': 9.0,
               'gust_day': '2026-12-08', 'gust_day_max_kmh': 20.0, 'gust_samples': 7}
        E.merge_daily_extrema(obs, old, (2.0, 11.0, 30, {
            'sample_min_at_utc': '2026-12-08T04:00:00Z',
            'sample_max_at_utc': '2026-12-08T10:00:00Z',
            'gust_day_max_kmh': 18.0, 'gust_samples': 5,
        }), '2026-12-08')
        self.assertEqual((obs['tmin'], obs['tmax']), (1.7, 11.0))
        self.assertIsNone(obs['extrema_sampled_min_at_utc'])
        self.assertEqual(obs['extrema_sampled_max_at_utc'], '2026-12-08T10:00:00Z')
        self.assertEqual(obs['gust_day_max_kmh'], 20.0)
        self.assertEqual(obs['gust_day_source'], 'ecowitt_history_5min_sampled')
        next_day = {'temp': 6.0, 'last': '2026-12-08T23:10:00Z'}
        E.merge_daily_extrema(next_day, old, None, '2026-12-09')
        self.assertIsNone(next_day['tmin'])
        self.assertIsNone(next_day['tmax'])


if __name__ == '__main__':
    unittest.main()
