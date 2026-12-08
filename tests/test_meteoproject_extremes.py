"""MeteoProject public station labels are parsed as provider daily values."""
import importlib.util
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    'meteoproject_extrema', Path(__file__).resolve().parents[1] / 'scripts/update_meteoproject.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class MeteoProjectExtremaTests(unittest.TestCase):
    def test_daily_temperature_order_rain_counter_and_gust_label(self):
        page = '''<html><body>
        Dati aggiornati il 08/12/26 alle ore 11.09
        Temperatura: 10.5 °C
        Estremi Oggi: 10.7°C (10.01) 1.7°C (06.35)
        Velocità attuale: 4.0 Km/h NE
        Raffica giornaliera: 22.0 Km/h
        Pioggia giorno: 0.0 mm
        Intensità: 0.0 mm/h
        Pressione: 1015.0 hPa
        Umidità: 80 %
        </body></html>'''
        row = M.parse_page(page)
        self.assertEqual((row['tmax'], row['tmin']), (10.7, 1.7))
        self.assertEqual(row['extrema_day'], '2026-12-08')
        self.assertEqual(row['extrema_source'], 'meteoproject_provider_daily')
        self.assertEqual(row['gust_day_max_kmh'], 22.0)
        self.assertEqual(row['gust_day_source'], 'meteoproject_provider_daily')
        self.assertEqual(row['rain_today'], 0.0)

    def test_same_day_source_failure_response_cannot_erase_extremes_or_counters(self):
        row = dict(extrema_day='2026-12-08', tmin=None, tmax=None, rain_today=None, gust_day_max_kmh=None)
        previous = dict(extrema_day='2026-12-08', tmin=1.7, tmax=10.7,
                        rain_today=3.2, gust_day_max_kmh=44.0)
        M.preserve_same_day_values(row, previous)
        self.assertEqual((row['tmin'], row['tmax']), (1.7, 10.7))
        self.assertEqual(row['rain_today'], 3.2)
        self.assertEqual(row['gust_day_max_kmh'], 44.0)

    def test_same_day_source_failure_response_cannot_erase_extremes_or_counters(self):
        row = dict(extrema_day='2026-12-08', tmin=None, tmax=None, rain_today=None, gust_day_max_kmh=None)
        previous = dict(extrema_day='2026-12-08', tmin=1.7, tmax=10.7,
                        rain_today=3.2, gust_day_max_kmh=44.0)
        M.preserve_same_day_values(row, previous)
        self.assertEqual((row['tmin'], row['tmax']), (1.7, 10.7))
        self.assertEqual(row['rain_today'], 3.2)
        self.assertEqual(row['gust_day_max_kmh'], 44.0)


if __name__ == '__main__':
    unittest.main()
