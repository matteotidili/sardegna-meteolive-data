import importlib.util
from pathlib import Path
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

spec = importlib.util.spec_from_file_location('local_stations', Path(__file__).parents[1] / 'scripts/update_local_stations.py')
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


def page(date='18/11/26', temperature='20.2'):
    return f"""<html><script>Temperatura 99 °C</script><body>
    <p>Dati aggiornati alle ore <b>17:05</b> del <strong>{date}</strong></p>
    <table><tr><td>Temperatura</td><td>{temperature}&nbsp;°C</td></tr>
    <tr><td>MAX</td><td>22.9 °C alle 11:36</td></tr>
    <tr><td>MIN</td><td>18.4 °C alle 0:00</td></tr>
    <tr><td>Umidita'</td><td>81 %</td></tr>
    <tr><td>Pressione</td><td>1009.5 hPa</td></tr>
    <tr><td>Precipitazione Oggi</td><td>0.0 mm</td></tr>
    <tr><td>Velocita' del vento</td><td>20.9 km/hr</td></tr>
    <tr><td>Direzione del vento</td><td>W</td></tr>
    <tr><td>Intensita' pioggia</td><td>0.0 mm/hr</td></tr>
    <tr><td>Max Vento</td><td>a 45.1 km/hr alle 13:02</td></tr></table>
    Estremi Mensili Max Vento a 56.3 km/hr</body></html>"""


class LocalStationsTests(unittest.TestCase):
    def test_observation_units_and_daily_extremes(self):
        row = collector.parse_domusnovas(page())
        self.assertEqual(row['last'], '2026-11-18T16:05:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (20.2, 18.4, 22.9))
        self.assertEqual((row['rh'], row['pressure_hpa']), (81, 1009.5))
        self.assertEqual((row['wind_kmh'], row['wind_dir'], row['gust_kmh']), (20.9, 270, 45.1))
        self.assertEqual((row['rain_today'], row['rain_rate']), (0, 0))
        self.assertIsNone(row['rain_48h'])

    def test_summer_timezone_and_original_date(self):
        self.assertEqual(collector.parse_domusnovas(page('18/07/26'))['last'], '2026-07-18T15:05:00+00:00')
        self.assertEqual(collector.parse_domusnovas(page(temperature='-2,5'))['temp'], -2.5)

    def test_missing_or_invalid_data_is_not_published(self):
        with self.assertRaises(ValueError):
            collector.parse_domusnovas(page().replace('Dati aggiornati alle ore', 'Aggiornamento'))
        with self.assertRaises(ValueError):
            collector.parse_domusnovas(page(temperature='---'))
        with self.assertRaises(ValueError):
            collector.parse_domusnovas(page(temperature='999'))

    def test_same_day_extremes_never_move_toward_the_current_temperature(self):
        row = dict(station_id='station-a', last='2026-11-18T17:05:00Z', temp=15.0,
                   tmin=2.0, tmax=20.0)
        old = dict(station_id='station-a', last='2026-11-18T16:55:00Z', temp=16.0,
                   tmin=1.7, tmax=21.5, extrema_day='2026-11-18', extrema_samples=100)
        collector.add_sampled_temperature_extremes([row], {'station-a': old})
        self.assertEqual((row['tmin'], row['tmax']), (1.7, 21.5))
        self.assertEqual(row['extrema_source'], 'provider_reported_daily')
        self.assertEqual(row['extrema_coverage'], 'provider_daily_values')

    def test_implausible_same_day_weatherlink_extreme_is_not_retained(self):
        row = dict(station_id='marina-olbia-weatherlink', last='2026-12-08T10:52:00Z',
                   temp=11.9, tmin=-26.7, tmax=12.7)
        old = dict(station_id='marina-olbia-weatherlink', last='2026-12-08T10:42:00Z',
                   temp=10.8, tmin=-26.7, tmax=12.2, extrema_day='2026-12-08')
        collector.add_sampled_temperature_extremes([row], {row['station_id']: old})
        self.assertEqual(row['tmin'], 11.9)
        self.assertEqual(row['tmax'], 12.7)
        self.assertTrue(row['tmin_provisional'])
        self.assertIn('retained_tmin', row['extrema_anomaly_fields'])

    def test_previous_day_extremes_are_not_carried_into_a_new_civil_day(self):
        row = dict(station_id='station-a', last='2026-11-19T00:05:00Z', temp=15.0,
                   tmin=None, tmax=None)
        old = dict(station_id='station-a', last='2026-11-18T23:55:00Z', temp=10.0,
                   tmin=1.7, tmax=21.5, extrema_day='2026-11-18', extrema_samples=100)
        collector.add_sampled_temperature_extremes([row], {'station-a': old})
        self.assertEqual((row['tmin'], row['tmax']), (15.0, 15.0))
        self.assertEqual(row['extrema_day'], '2026-11-19')

    def test_removed_source_is_not_republished_from_retained_snapshot(self):
        old = dict(station_id='marina-olbia-weatherlink', last='2026-12-08T10:42:00Z',
                   temp=10.8, tmin=2.0, tmax=12.2)
        row = dict(station_id='olbia-weatherlink', name='Olbia Meteo',
                   last='2026-12-08T10:52:00Z', temp=11.9, tmin=3.0, tmax=12.7)
        result = collector.collect([('olbia-weatherlink', lambda: row)], dict(stations=[old]))
        self.assertEqual([s['station_id'] for s in result['stations']], ['olbia-weatherlink'])
        self.assertNotIn('marina-olbia-weatherlink', result['errors'])

    def test_untyped_current_gust_is_not_published_as_daily_max(self):
        now = datetime.now(timezone.utc)
        row = dict(station_id='unknown-current-gust', name='Test', temp=10.0,
                   tmin=None, tmax=None, gust_kmh=70.0, last=now.isoformat())
        result = collector.collect([('unknown-current-gust', lambda: row)], {})
        published = result['stations'][0]
        self.assertIsNone(published.get('gust_day_max_kmh'))


def alberti_payload():
    stamp = datetime(2026, 11, 18, 16, 30, tzinfo=timezone.utc).timestamp()
    def record(name, converted, unit, raw=None):
        return dict(sensorDataName=name, convertedValue=converted, unitLabel=unit, value=raw)
    return dict(
        lastReceived=stamp * 1000,
        currConditionValues=[record('Temp', '21,8', '°C', 71.3), record('Hum', '75,6', '%'),
                             record('Wind Speed', '22,5', 'km/h', 14), record('Wind Direction', '5760', '', 256),
                             record('Barometer', '1.009,1', 'hPa'), record('Rain Rate', '0,0', 'mm/h')],
        highLowValues=[record('High Temp', '24,1', '°C'), record('Low Temp', '19,4', '°C'),
                       record('High Wind Speed', '46,7', 'km/h'),
                       record('High Temp Time', '', '', stamp - 3600), record('Low Temp Time', '', '', stamp - 7200)],
        aggregatedValues=[dict(sensorDataName='Rain', unitLabel='mm', convertedValues=dict(DAY='0,0', MONTH='13,7'))],
    )


class AlbertiTests(unittest.TestCase):
    def test_public_summary_metric_units_and_raw_wind_direction(self):
        row = collector.parse_alberti(alberti_payload())
        self.assertEqual(row['station_id'], 'liceo-alberti-cagliari')
        self.assertEqual(row['last'], '2026-11-18T16:30:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (21.8, 19.4, 24.1))
        self.assertEqual((row['wind_kmh'], row['wind_dir'], row['gust_kmh']), (22.5, 256, 46.7))
        self.assertEqual((row['rain_today'], row['rain_rate'], row['pressure_hpa']), (0, 0, 1009.1))

    def test_geremeas_identity_and_console_rain_rate_unit(self):
        payload = alberti_payload()
        payload['currConditionValues'][-1].update(sensorDataTypeId=615, convertedValue='2,4', unitLabel='mm')
        row = collector.parse_alberti(payload, dict(station_id='geremeas-weatherlink', name='Geremeas', lat=39.164, lon=9.386, elev=10, source_url=collector.GEREMEAS_URL))
        self.assertEqual(row['station_id'], 'geremeas-weatherlink')
        self.assertEqual(row['rain_rate'], 2.4)
        self.assertEqual(row['source_url'], collector.GEREMEAS_URL)
        self.assertEqual(row['temp'], 21.8)

    def test_missing_extreme_time_does_not_discard_live_observation(self):
        payload = alberti_payload()
        payload['highLowValues'][3]['value'] = '--'
        payload['highLowValues'][4]['value'] = 0
        row = collector.parse_alberti(payload)
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (21.8, 19.4, 24.1))

    def test_legacy_hhmm_extreme_times_are_not_unix_dates(self):
        payload = alberti_payload()
        payload['highLowValues'][3]['value'] = 1344
        payload['highLowValues'][4]['value'] = 1
        payload['highLowValues'].append(dict(sensorDataName='High Wind Speed Time', value=344))
        row = collector.parse_alberti(payload)
        self.assertEqual((row['tmin'], row['tmax'], row['gust_kmh']), (19.4, 24.1, 46.7))

    def test_gross_erroneous_minimum_does_not_replace_valid_current_data(self):
        payload = alberti_payload()
        payload['highLowValues'][1]['convertedValue'] = '-28,5'
        row = collector.parse_alberti(payload)
        self.assertIsNone(row['tmin'])
        self.assertEqual((row['temp'], row['tmax']), (21.8, 24.1))

    def test_explicit_imperial_units_are_converted_once(self):
        payload = alberti_payload()
        payload['currConditionValues'][0].update(convertedValue='71.6', unitLabel='°F')
        payload['currConditionValues'][2].update(convertedValue='10', unitLabel='mph')
        payload['aggregatedValues'][0].update(unitLabel='in', convertedValues=dict(DAY='1.0'))
        row = collector.parse_alberti(payload)
        self.assertEqual(row['temp'], 22)
        self.assertEqual(row['wind_kmh'], 16.1)
        self.assertEqual(row['rain_today'], 25.4)

    def test_old_extremes_are_not_attached_to_a_new_observation_day(self):
        payload = alberti_payload()
        payload['highLowValues'][3]['value'] -= 86400
        self.assertIsNone(collector.parse_alberti(payload)['tmax'])

    def test_missing_timestamp_or_unavailable_public_data_is_rejected(self):
        payload = alberti_payload()
        payload['lastReceived'] = None
        with self.assertRaises(ValueError):
            collector.parse_alberti(payload)
        with self.assertRaises(ValueError):
            collector.parse_alberti(dict(noAccess=True))

    def test_one_source_failure_preserves_original_time_and_other_station(self):
        old = collector.parse_domusnovas(page())
        new = collector.parse_alberti(alberti_payload())
        def unavailable():
            raise OSError('source down')
        document = collector.collect([('domusnovas-meteo', unavailable), ('liceo-alberti-cagliari', lambda: new)], dict(stations=[old]))
        self.assertEqual([row['station_id'] for row in document['stations']], [old['station_id'], new['station_id']])
        self.assertEqual(document['stations'][0]['last'], old['last'])
        self.assertEqual(document['stations'][0]['temp'], old['temp'])
        self.assertEqual(document['stations'][0]['extrema_day'], '2026-11-18')
        self.assertEqual(document['errors'], {'domusnovas-meteo': 'OSError'})


def ecowitt_share_payload():
    def record(value, unit, time='Today 18:40'):
        return dict(value=str(value), unit=unit, time=time)
    return dict(errcode='0', data={
        'temp': {'data': {'tempf': record(20.1, '℃'), 'min_daily_tempf': record(18.8, '℃'), 'max_daily_tempf': record(20.8, '℃'), 'humidity': record(89, '%')}},
        'tempin': {'data': {'tempf': record(99, '℃')}},
        'wind': {'data': {'windspeedmph': record(7.2, 'km/h'), 'winddir': record(262, 'º'), 'max_daily_windgustmph': record(51.5, 'km/h')}},
        'rain': {'data': {'dailyrainin': record(0, 'mm'), 'rainratein': record(0, 'mm/hr')}},
        'pressure': {'data': {'baromrelin': record(1014.7, 'hPa')}},
    })


class EcowittSharedStationTests(unittest.TestCase):
    received = datetime(2026, 11, 18, 17, 40, 8, tzinfo=timezone.utc)

    def test_outdoor_observation_time_units_and_extremes(self):
        row = collector.parse_iglesias_share(ecowitt_share_payload(), self.received)
        self.assertEqual(row['last'], '2026-11-18T17:40:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (20.1, 18.8, 20.8))
        self.assertEqual((row['wind_kmh'], row['wind_dir'], row['gust_kmh']), (7.2, 262, 51.5))
        self.assertEqual(row['pressure_hpa'], 1014.7)
        self.assertEqual(row['location_precision'], 'street')
        self.assertNotIn('tempin', row)

    def test_yesterdays_sensor_keeps_its_date_and_omits_todays_totals(self):
        payload = ecowitt_share_payload()
        payload['data']['temp']['data']['tempf']['time'] = 'Yesterday 23:55'
        row = collector.parse_iglesias_share(payload, self.received)
        self.assertEqual(row['last'], '2026-11-17T22:55:00+00:00')
        self.assertIsNone(row['tmin'])
        self.assertIsNone(row['rain_today'])

    def test_bad_or_missing_sensor_data_is_rejected(self):
        payload = ecowitt_share_payload()
        del payload['data']['temp']['data']['tempf']['time']
        with self.assertRaises(ValueError):
            collector.parse_iglesias_share(payload, self.received)
        with self.assertRaises(ValueError):
            collector.parse_iglesias_share(dict(errcode='1'), self.received)



class MeteoNovasTests(unittest.TestCase):
    def test_distinct_station_metadata_and_outdoor_values(self):
        received = datetime(2026, 11, 18, 17, 40, 8, tzinfo=timezone.utc)
        row = collector.parse_iglesias_share(ecowitt_share_payload(), received, collector.METEONOVAS_METADATA)
        self.assertEqual(row['station_id'], 'domusnovas-meteonovas-ecowitt')
        self.assertEqual(row['name'], 'Domusnovas – MeteoNovas')
        self.assertEqual((row['lat'], row['lon'], row['elev']), (39.327500, 8.648056, 154))
        self.assertEqual((row['sensor_elevation_m'], row['sensor_height_m']), (164, 10))
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (20.1, 18.8, 20.8))
        self.assertEqual((row['last'], row['gust_kmh']), ('2026-11-18T17:40:00+00:00', 51.5))
        self.assertEqual(row['source_url'], collector.METEONOVAS_SHARE)
        self.assertNotIn('tempin', row)
        old = collector.parse_iglesias_share(ecowitt_share_payload(), received)
        self.assertEqual(old['station_id'], 'iglesias-marco-polo-ecowitt')
        self.assertEqual(old['location_precision'], 'street')

    def test_previous_day_extrema_are_not_used_for_new_day(self):
        received = datetime(2026, 11, 18, 17, 40, 8, tzinfo=timezone.utc)
        payload = ecowitt_share_payload()
        payload['data']['temp']['data']['tempf']['time'] = 'Yesterday 23:55'
        row = collector.parse_iglesias_share(payload, received, collector.METEONOVAS_METADATA)
        self.assertIsNone(row['tmin'])
        self.assertIsNone(row['tmax'])
        self.assertIsNone(row['rain_today'])


def oroseimeteo_payload():
    return dict(ok=True, generated_at='2026-11-18T19:00:58+01:00', stations={
        'orosei': dict(name='Orosei Centro', updated_at='2026-11-18 19:00:47',
            temperature=22.2, temp_min=20.7, temp_max=24.8, humidity=68,
            pressure=1007.4, wind_speed=24.1, wind_dir_deg=289,
            gust=24.1, gust_day=48.3, rain_day=0, rain_rate=0),
    })


class OroseiMeteoTests(unittest.TestCase):
    def test_original_sensor_time_metric_values_and_daily_gust(self):
        row = collector.parse_oroseimeteo(oroseimeteo_payload(), 'orosei')
        self.assertEqual(row['last'], '2026-11-18T18:00:47+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (22.2, 20.7, 24.8))
        self.assertEqual((row['wind_kmh'], row['wind_dir'], row['gust_kmh']), (24.1, 289, 48.3))
        self.assertEqual((row['rain_today'], row['rain_rate']), (0, 0))
        self.assertEqual(row['elev'], 19)

    def test_summer_time_and_previous_day_do_not_invent_current_daily_extremes(self):
        p = oroseimeteo_payload()
        p['generated_at'] = '2026-07-19T00:05:00+02:00'
        p['stations']['orosei']['updated_at'] = '2026-07-18 23:59:00'
        row = collector.parse_oroseimeteo(p, 'orosei')
        self.assertEqual(row['last'], '2026-07-18T21:59:00+00:00')
        self.assertIsNone(row['tmin'])
        self.assertIsNone(row['rain_today'])

    def test_missing_observation_or_changed_identity_rejected(self):
        p = oroseimeteo_payload()
        with self.assertRaises(ValueError):
            collector.parse_oroseimeteo(p, 'aratha')
        p['stations']['orosei']['name'] = 'Another station'
        with self.assertRaises(ValueError):
            collector.parse_oroseimeteo(p, 'orosei')



class QuartuMeteoTests(unittest.TestCase):
    def test_metric_outdoor_values_daily_gust_and_original_utc_time(self):
        current = dict(timestamp='2026-11-18T18:10:14.652Z', outsideTempC=20.833333,
            insideTempC=99, outsideHumidityPct=82, barometerHpa=1009.855,
            windSpeedKmh=6.437, windDirectionDeg=255, dayRainMm=0, rainRateMmPerHour=0)
        extremes = dict(timestamp='2026-11-18T18:06:59Z', dayHighOutsideTempC=24.333,
            dayLowOutsideTempC=18.4444, dayHighWindGustKmh=41.84284)
        row = collector.parse_quartumeteo(current, extremes)
        self.assertEqual(row['last'], '2026-11-18T18:10:14.652000+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (20.8, 18.4, 24.3))
        self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['pressure_hpa']), (6.4, 41.8, 1009.9))
        self.assertNotIn('insideTempC', row)

    def test_stale_extremes_omitted_and_missing_outdoor_rejected(self):
        current = dict(timestamp='2026-11-18T23:10:00Z', outsideTempC=18)
        extremes = dict(timestamp='2026-11-18T18:00:00Z', dayHighOutsideTempC=24)
        self.assertIsNone(collector.parse_quartumeteo(current, extremes)['tmax'])
        self.assertIsNone(collector.parse_quartumeteo(current, {})['tmin'])
        with self.assertRaises(ValueError):
            collector.parse_quartumeteo(dict(timestamp=current['timestamp'], insideTempC=20), {})



class DesuloTests(unittest.TestCase):
    page = """<style>Temperatura: 99 °C</style><body>
        Dati aggiornati il 18/11/26 alle ore 19.25
        Temperatura: 13.7 °C Umidità: 90 % Percepita: 14 °C
        Estremi Oggi: 14.7 °C (13.37) 12.9 °C (00.24)
        Dew Point: 12.2 °C Pressione: 1012.3 hPa
        Velocità attuale: 1.6 Km/h SSE Media: 3.2 Km/h
        Raffica giornaliera: 46.7 Km/h Ora Raffica: 13.48
        Pioggia giorno: 8.8 mm Intensità: 0.0 mm/h Intensità massima: 10.2 mm/h
        </body>"""

    def test_observation_extremes_and_current_not_maximum_rain_rate(self):
        row = collector.parse_desulo(self.page)
        self.assertEqual(row['last'], '2026-11-18T18:25:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (13.7, 12.9, 14.7))
        self.assertEqual((row['wind_kmh'], row['wind_dir'], row['gust_kmh']), (1.6, 157.5, 46.7))
        self.assertEqual((row['rain_today'], row['rain_rate']), (8.8, 0))
        self.assertEqual(row['elev'], 945)

    def test_missing_timestamp_or_outdoor_temperature_rejected(self):
        with self.assertRaises(ValueError):
            collector.parse_desulo(self.page.replace('Dati aggiornati il', 'Unknown'))
        with self.assertRaises(ValueError):
            collector.parse_desulo(self.page.replace('Temperatura: 13.7', 'Temperatura: --'))



class BittiTests(unittest.TestCase):
    now = datetime(2026, 12, 8, 11, 40, tzinfo=timezone.utc)

    def page(self, name='Bitti (NU)', stamp='2026-12-08 12:35:13', gust='6.6'):
        header = ['Stazione', 'Quota', 'Data', 'Temp [C]', 'Min [C]', 'Max [C]',
                  'Ur [%]', 'Dp [C]', 'Vento [km/h]', 'Dir', 'Raffica [km/h]',
                  'Pg [mm]', 'Pm [mm]']
        values = [name, '550', stamp, '10.8', '1.5', '10.8', '70', '5.4',
                  '0', 'WSW', gust, '0.3', '3.3']
        def tr(items, tag):
            return '<tr>' + ''.join(f'<{tag}>{v}</{tag}>' for v in items) + '</tr>'
        return '<table>' + tr(header, 'th') + tr(values, 'td') + '</table>'

    def test_source_values_and_original_time(self):
        row = collector.parse_bitti(self.page(), self.now)
        self.assertEqual(row['station_id'], 'bitti-sardegna-clima')
        self.assertEqual(row['last'], '2026-12-08T11:35:13+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (10.8, 1.5, 10.8))
        self.assertEqual((row['rh'], row['dewpoint'], row['wind_kmh'], row['wind_dir']), (70, 5.4, 0, 247.5))
        self.assertEqual((row['gust_day_max_kmh'], row['rain_today']), (6.6, 0.3))
        self.assertIsNone(row['pressure_hpa'])
        self.assertIsNone(row['rain_rate'])

    def test_public_fetch_uses_headers_required_by_source(self):
        class Headers:
            @staticmethod
            def get_content_charset():
                return 'utf-8'

        class Response:
            headers = Headers()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return self_page.encode('utf-8')

        # The source parser rejects observations older than 90 minutes. Keep
        # this transport-only test independent of the runner's execution time.
        self_page = self.page(stamp=datetime.now(ZoneInfo('Europe/Rome')).strftime('%Y-%m-%d %H:%M:%S'))
        with patch.object(collector.urllib.request, 'urlopen', return_value=Response()) as urlopen:
            row = collector.fetch_bitti()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, collector.SARDEGNA_CLIMA_TABLE_URL)
        self.assertEqual(request.get_header('User-agent'), 'Mozilla/5.0 (compatible; SardegnaMeteoLive/1.0)')
        self.assertEqual(request.get_header('Referer'), collector.BITTI_URL)
        self.assertEqual(row['station_id'], 'bitti-sardegna-clima')

    def test_missing_value_not_zero_and_changed_identity_rejected(self):
        self.assertIsNone(collector.parse_bitti(self.page(gust=''), self.now)['gust_kmh'])
        with self.assertRaises(ValueError):
            collector.parse_bitti(self.page(name='Bitti Agro (NU)'), self.now)
        with self.assertRaises(ValueError):
            collector.parse_bitti(self.page(stamp='2026-12-07 12:35:13'), self.now)
        with self.assertRaises(ValueError):
            collector.parse_bitti(self.page().replace('Min [C]', 'Different'), self.now)

    def test_summer_timezone(self):
        row = collector.parse_bitti(self.page(stamp='2026-07-08 12:35:13'),
                                    datetime(2026, 7, 8, 10, 40, tzinfo=timezone.utc))
        self.assertEqual(row['last'], '2026-07-08T10:35:13+00:00')


class ChiaTests(unittest.TestCase):
    page = """<html><body>
    Dati ricevuti: 09/12/2026 08:40
    Secco Temperatura: 13.4°C Umidità: 74% P.to Rugiada: 8.9°C
    Vento: NNO 0.1 km/h Raffica: 0.0 km/h Barometro: 1027.0 hPa
    Pioggia odierna: 0.0 mm
    DIRETTA METEO DA CHIA (Ca) - Sardegna
    Dati ricevuti: @ 09/12/2026 08:40 - prossimo aggiornamento alle 08:45
    Oggi Ieri Max: 13.5°C 08:36 16.2°C 14:53 Min: 7.9°C 01:10 8.9°C 07:33
    Raffica: 0.0 0 Bft - Calma Oggi: 11.3 00:16 Raffica mese: 30.6 Dic 2
    Pioggia odierna: 0.0 mm Accumulo (/hr): 0.00 mm Pioggia ieri: 0.0 mm
    </body></html>"""
    now = datetime(2026, 12, 9, 7, 45, tzinfo=timezone.utc)

    def test_native_extrema_current_gust_and_original_observation(self):
        row = collector.parse_chia(self.page, self.now)
        self.assertEqual(row['station_id'], 'chia-meteochia')
        self.assertEqual(row['last'], '2026-12-09T07:40:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (13.4, 7.9, 13.5))
        self.assertEqual((row['rh'], row['dewpoint'], row['pressure_hpa']), (74, 8.9, 1027))
        self.assertEqual((row['wind_kmh'], row['wind_dir']), (0.1, 337.5))
        self.assertEqual((row['gust_kmh'], row['gust_day_max_kmh']), (0, 11.3))
        self.assertEqual((row['rain_today'], row['rain_rate']), (0, 0))

    def test_stale_identity_and_missing_temperature_rejected(self):
        with self.assertRaises(ValueError):
            collector.parse_chia(self.page, datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc))
        with self.assertRaises(ValueError):
            collector.parse_chia(self.page.replace('DIRETTA METEO DA CHIA', 'DIRETTA METEO DA ALTRO'), self.now)
        with self.assertRaises(ValueError):
            collector.parse_chia(self.page.replace('Temperatura: 13.4°C', 'Temperatura: --'), self.now)

    def test_summer_timezone_and_missing_extremes(self):
        row = collector.parse_chia(self.page.replace('09/12/2026', '09/07/2026').replace('Max: 13.5°C', 'Max: --'),
                                   datetime(2026, 7, 9, 6, 45, tzinfo=timezone.utc))
        self.assertEqual(row['last'], '2026-07-09T06:40:00+00:00')
        self.assertIsNone(row['tmin'])
        self.assertIsNone(row['tmax'])

    def test_previous_day_daily_values_not_reused(self):
        page = self.page.replace('08:40', '23:55')
        row = collector.parse_chia(page, datetime(2026, 12, 9, 23, 5, tzinfo=timezone.utc))
        self.assertIsNone(row['rain_today'])
        self.assertIsNone(row['tmin'])
        self.assertIsNone(row['gust_day_max_kmh'])


class AdditionalPublicStationsTests(unittest.TestCase):
    def test_tonara_uses_observation_time(self):
        row = collector.parse_tonara(dict(updatedAt='2026-11-18T19:30:32+01:00', fetchedAt='2026-11-18T20:00:00+01:00', tempC=13.6, gustKmh=59.5))
        self.assertEqual(row['last'], '2026-11-18T18:30:32+00:00')
        self.assertEqual(row['gust_kmh'], 59.5)
        with self.assertRaises(ValueError):
            collector.parse_tonara(dict(updatedAt='2026-11-18T19:30:32+01:00',tempC=None))

    def test_laconi_daily_extremes_exclude_yesterday(self):
        row = collector.parse_laconi('Dati ricevuti : 18/11/2026 19:33 Temperatura:16.2°C Vento: O 0.0 km/h Oggi Ieri Max:19.3°C14:29 18.6°C14:00 Min:15.6°C00:00 12.6°C05:20 Pioggia odierna:0.4mm Accumulo (/hr):0.0mm')
        self.assertEqual((row['tmin'],row['tmax'],row['wind_dir']), (15.6,19.3,270))
        self.assertEqual(row['rain_today'],0.4)

    def test_serramanna_decimal_units_and_midnight_rain(self):
        p = dict(location='Serramanna',update='18/11/2026 19:30:00',latitude='N 39°25\'36"',longitude='E 08°55\'22"',temp='20,7',tempunit='°C',press='1010,4',pressunit='mb',rainunit='mm',rmidnight='1,2',rfall='4,5',rrate='0,0',rollovertime='9am',tempTL='18,1')
        row = collector.parse_serramanna(p)
        self.assertEqual((row['temp'],row['pressure_hpa'],row['rain_today']), (20.7,1010.4,1.2))
        self.assertAlmostEqual(row['lat'],39.4266666667)
        self.assertIsNone(row['tmin'])

    def test_meana_uses_outdoor_and_sea_level_pressure(self):
        p = dict(station=dict(city='meanasardo',units='C,hPa,kmh,mm,m,cm',lat='39.5643'),time=dict(unixtime='1795026950'),temperature=dict(current='16.0',intemp='23.7'),barometer=dict(current='1012.2',pressure='944.7'),rain=dict(current='0',currrate=None))
        row=collector.parse_meana(p)
        self.assertEqual((row['temp'],row['pressure_hpa'],row['rain_rate']), (16,1012.2,0))
        self.assertEqual(row['lat'],39.95)
        p['rain']['current']='1'
        self.assertIsNone(collector.parse_meana(p)['rain_rate'])

    def test_legacy_seconds_grouped_pressure_and_identity(self):
        row=collector.parse_desulo('Dati aggiornati il 18/11/26 alle ore 19:33:59 Temperatura:15.2°C Pressione:1,008.5hPa Velocità attuale:30.6Km/h da W Raffica giornaliera:82.8Km/h',dict(station_id='nolza',name='Nolza'))
        self.assertEqual((row['station_id'],row['pressure_hpa'],row['wind_dir']),('nolza',1008.5,270))
        self.assertEqual(row['last'],'2026-11-18T18:33:59+00:00')


class MeteomanAndDecimomannuTests(unittest.TestCase):
    def test_weatherlink_text_units_and_observation_time(self):
        values=['-']*54
        for i,v in {0:'18/11/26',1:'19:50',2:'19.9',3:'74',5:'11.3',7:'26',8:'0',9:'1.2',10:'1010.2',13:'km/hr',14:'°C',15:'hPa',16:'mm',26:'21.9',28:'16.9',32:'56.3'}.items(): values[i]=v
        row=collector.parse_meteoman('|'.join(values))
        self.assertEqual((row['temp'],row['tmin'],row['tmax'],row['rain_today']), (19.9,16.9,21.9,1.2))
        self.assertEqual(row['last'],'2026-11-18T18:50:00+00:00')
        values[2]='--'
        with self.assertRaises(ValueError): collector.parse_meteoman('|'.join(values))

    def test_decimomannu_identity_and_daily_extremes(self):
        row=collector.parse_decimomannu('Dati aggiornati il 18/11/26 alle ore 19.52 Temperatura:20.1°C Estremi Oggi:23.7°C ( 13.20 )19.2°C (02.02) Velocità attuale:1.6 Km/h NNW Raffica giornaliera:45.1 Km/h')
        self.assertEqual((row['station_id'],row['temp'],row['tmin'],row['tmax']),('decimomannu-meteoproject',20.1,19.2,23.7))
        self.assertIsNone(row['elev'])

    def test_desulo_label_updated_during_outage(self):
        def fail(): raise OSError('offline')
        old=dict(station_id='desulo-bakumeteo',name='Desulo – BakuMeteo',last='2026-11-18T18:00:00Z')
        p=collector.collect([('desulo-bakumeteo',fail),('other',lambda:dict(station_id='other'))],dict(stations=[old]))
        self.assertEqual(p['stations'][0]['name'],'Desulo')
        self.assertEqual(p['stations'][0]['last'],old['last'])


class CalettaTests(unittest.TestCase):
    def test_knots_daily_gust_and_unknown_rain_period(self):
        row=collector.parse_caletta('22:03:33 18/11/2026 Vento Attuale:2.9 kts Direzione:SSW Raffica MAX:2.9 kts Raffica MAX OGGI:26.8 kts Temperatura:18.5 °C Umidità:70 % Pioggia:0.0 mm Pressione:1012.2 hpa')
        self.assertAlmostEqual(row['wind_kmh'],5.371)
        self.assertAlmostEqual(row['gust_kmh'],49.634)
        self.assertEqual(row['last'],'2026-11-18T21:03:33+00:00')
        self.assertEqual(row['wind_dir'],202.5)
        self.assertIsNone(row['rain_today'])
        with self.assertRaises(ValueError): collector.parse_caletta('Vento Attuale:2.9 kts')



class SanSperateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 9, 13, 16, tzinfo=timezone.utc)
        self.data = dict(updated='2026-12-09 14.15', status='online', T=15.9,
                         H=69, D=10.2, P=1024.21, W=2.88, G=9.37, B=295,
                         minT='1.3', maxT='16.1', maxG='9.4',
                         totalR='0.000', RR=0)

    def test_native_observation_and_daily_extrema(self):
        row = collector.parse_san_sperate(self.data, self.now)
        self.assertEqual(row['last'], '2026-12-09T13:15:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (15.9, 1.3, 16.1))
        self.assertEqual((row['gust_kmh'], row['gust_day_max_kmh']), (9.37, 9.4))
        self.assertEqual(row['rain_today'], 0)
        self.assertIsNone(row['rain_48h'])

    def test_stale_and_offline_rejected(self):
        with self.assertRaises(ValueError):
            collector.parse_san_sperate(dict(self.data, updated='2026-12-08 14.15'), self.now)
        with self.assertRaises(ValueError):
            collector.parse_san_sperate(dict(self.data, status='offline'), self.now)

    def test_cross_midnight_does_not_import_previous_daily_extrema(self):
        row = collector.parse_san_sperate(
            dict(self.data, updated='2026-12-09 23.55'),
            datetime(2026, 12, 9, 23, 10, tzinfo=timezone.utc))
        self.assertIsNone(row['tmin'])
        self.assertIsNone(row['tmax'])
        self.assertIsNone(row['rain_today'])
        self.assertIsNone(row['gust_day_max_kmh'])



class SinnaiTests(unittest.TestCase):
    def test_native_daily_extrema_and_distinct_gusts(self):
        page = ('Dati aggiornati il 09/12/26 alle ore 14.25 Temperatura: 15.7 °C '
                'Umidità: 66 % Estremi Oggi: 15.7°C (14:25) 7.7°C (07:15) '
                'Dew Point: 9.4°C Pressione: 1022.5 hPa Velocità attuale: 8.0 Km/h N '
                'Raffica: 9.0 Km/h Raffica giornaliera: 14.5 Km/h '
                'Pioggia giorno: 0.0 mm Intensità: 0.0 mm/h Stato Centralina: ONLINE')
        now = datetime(2026, 12, 9, 13, 30, tzinfo=timezone.utc)
        row = collector.parse_sinnai(page, now)
        self.assertEqual(row['last'], '2026-12-09T13:25:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (15.7, 7.7, 15.7))
        self.assertEqual((row['gust_kmh'], row['gust_day_max_kmh']), (9.0, 14.5))
        self.assertEqual(row['rain_today'], 0)
        with self.assertRaises(ValueError):
            collector.parse_sinnai(page.replace('09/12/26', '07/12/26'), now)
        with self.assertRaises(ValueError):
            collector.parse_sinnai(page.replace('ONLINE', 'OFFLINE'), now)



class SantAntiocoCentroTests(unittest.TestCase):
    def test_native_meteobridge_fields(self):
        page = ('Stazione meteo amatoriale di: Sant Antioco Dati ricevuti : 09/12/2026 15:01 '
                'Temperatura: 15.2°C Umidità: 64 % P.to Rugiada: 8.4°C '
                'Vento: ONO 20.5 km/h Raffica: 23.8 km/h Barometro: 1026.4 hPa '
                'Pioggia odierna: 1.6 mm Oggi Ieri Max: 16.8°C 13:27 15.9°C 13:08 '
                'Min: 4.8°C 01:44 5.2°C 07:32 Oggi: 31.3 km/h 14:26 Gust Month: 33.1 km/h '
                'Accumulo (/hr): 0.0 mm')
        now = datetime(2026, 12, 9, 14, 2, tzinfo=timezone.utc)
        row = collector.parse_santantioco_centro(page, now)
        self.assertEqual(row['last'], '2026-12-09T14:01:00+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (15.2, 4.8, 16.8))
        self.assertEqual((row['gust_kmh'], row['gust_day_max_kmh']), (23.8, 31.3))
        self.assertEqual((row['rain_today'], row['rain_rate'], row['wind_dir']), (1.6, 0, 292.5))
        with self.assertRaises(ValueError):
            collector.parse_santantioco_centro(page.replace('09/12/2026', '08/12/2026'), now)


class MeteoCloudGuspiniTests(unittest.TestCase):
    page = ('Guspini — Via Aldo Moro Italy · Sardegna · Sud Sardegna 94 m s.l.m. '
            '2026-12-09 17:00:53 (UTC+1) IGUSPI1 Dati Forniti da: Wunderground ONLINE '
            'Temperatura 12.8 °C ▼ 1.4 °C 05:15:53 ▲ 15.9 °C 14:00:54 '
            'Umidità 72 % Pressione 1022.99 hPa Vento 1.6 Km/h Dir.Attuale: W '
            'Raff.: 22.5 Km/h Max Raff.: 25.7 Km/h 16:45:53 '
            'Pioggia Giorn. 0.25 mm Rain Rate: 0.00 mm/h DEW POINT 7.8 °C')
    now = datetime(2026, 12, 9, 16, 13, tzinfo=timezone.utc)

    def test_native_values(self):
        row = collector.parse_meteocloud_guspini(self.page, self.now)
        self.assertEqual(row['last'], '2026-12-09T16:00:53+00:00')
        self.assertEqual((row['temp'], row['tmin'], row['tmax']), (12.8, 1.4, 15.9))
        self.assertEqual((row['gust_kmh'], row['gust_day_max_kmh']), (22.5, 25.7))
        self.assertEqual((row['wind_dir'], row['rain_today'], row['rain_rate']), (270, 0.25, 0))
        self.assertEqual((row['lat'], row['lon'], row['elev']), (39.546, 8.648, 94))

    def test_reject_stale_wrong_identity_offline_and_zero_humidity(self):
        for a,b in [('2026-12-09','2026-12-08'), ('IGUSPI1','IGUSPI5'),
                    ('ONLINE','OFFLINE'), ('Umidità 72','Umidità 0')]:
            with self.assertRaises(ValueError):
                collector.parse_meteocloud_guspini(self.page.replace(a,b), self.now)

    def test_zero_temperature_is_not_missing(self):
        row = collector.parse_meteocloud_guspini(self.page.replace('Temperatura 12.8','Temperatura 0.0').replace('▼ 1.4','▼ -1.4'), self.now)
        self.assertEqual(row['temp'], 0)


class MeteoCloudCarboniaTests(unittest.TestCase):
    now = datetime(2026, 12, 9, 16, 19, tzinfo=timezone.utc)

    def test_three_distinct_stations_and_native_values(self):
        cases = [
            (630, 'Via Sapri', 'ICARBO18', '17:15:16', 6.7, 16.3, 71, 0.0, 'W', 0.0, 0.0, 0.0, 72),
            (803, 'Via San Gennaro', 'ICARBO51', '17:14:49', 8.6, 16.9, 75, 14.2, 'SSE', 29.3, 38.9, 0.0, 115),
            (802, 'Via Caprera', 'ISARDEGN71', '17:14:00', 5.5, 16.4, 68, 13.7, 'NW', 23.8, 36.7, 1.52, 83),
        ]
        for key, street, pws, stamp, low, high, rh, wind, direction, gust, peak, rain, elev in cases:
            with self.subTest(key=key):
                page = (f'Carbonia — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 {stamp} (UTC+1) {pws} Dati Forniti da: Wunderground ONLINE '
                        f'Temperatura 13.3 °C ▼ {low} °C 02:20:00 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Pressione 1024.38 hPa Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 16:44:18 '
                        f'Pioggia Giorn. {rain} mm Rain Rate: 0.00 mm/h DEW POINT 8.9 °C')
                row = collector.parse_meteocloud(page, key, self.now)
                self.assertEqual(row['station_id'], f'carbonia-meteocloud-{key}')
                self.assertEqual(row['name'], f'Carbonia – {street}')
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (13.3, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh'], row['rain_today']), (wind, gust, peak, rain))
                self.assertEqual(row['elev'], elev)
                self.assertEqual(row['last'], '2026-12-09T16:' + stamp[3:] + '+00:00')
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, self.now)


class MeteoCloudSulcisTests(unittest.TestCase):
    def test_seven_distinct_public_stations(self):
        now = datetime(2026, 12, 9, 16, 32, tzinfo=timezone.utc)
        cases = [
            (809, "Musei", "Via Lamarmora", "IMUSEI1", 118, 12.2, 2.7, 16.0, 64, 2.9, "NNW", 11.5, 23.0, 0.51),
            (807, "Iglesias", "Via Fratelli Cairoli", "IIGLES31", 199, 11.8, 7.1, 14.7, 68, 0.0, "SE", 0.0, 3.9, 0.0),
            (806, "Iglesias", "Via Efisio Tola", "IIGLES29", 162, 12.3, 4.5, 16.5, 71, 7.6, "S", 9.3, 28.5, 1.02),
            (804, "Perdaxius", "Is Porcus", "IPERDA7", 136, 12.3, 4.2, 15.5, 71, 7.1, "WNW", 7.4, 27.7, 0.0),
            (652, "Sant'Anna Arresi", "Is Potettus", "ISANTA1581", 35, 13.8, 7.6, 16.3, 66, 24.0, "WNW", 26.2, 46.7, 0.81),
            (801, "Santadi", "Via Murdeu", "ISANTA2453", 113, 12.7, 4.6, 16.4, 64, 13.4, "NNW", 20.1, 36.7, 1.02),
            (800, "Santadi", "Via Terresoli", "ISANTA1009", 142, 12.2, 3.9, 16.6, 72, 5.4, "WSW", 5.4, 22.0, 0.51),
        ]
        ids = set()
        for key, city, street, pws, elev, temp, low, high, rh, wind, direction, gust, peak, rain in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 17:30:00 (UTC+1) {pws} Dati Forniti da: Wunderground ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 00:10:12 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 15:09:58 '
                        f'Pioggia Giorn. {rain} mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], f'{city} – {street}')
                self.assertEqual(row['last'], '2026-12-09T16:30:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh'], row['rain_today']), (wind, gust, peak, rain))
                self.assertNotIn(row['station_id'], ids)
                ids.add(row['station_id'])
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)
        self.assertEqual(len(ids), 7)


class MeteoCloudAdditionalStationsTests(unittest.TestCase):
    def test_five_public_stations(self):
        now = datetime(2026, 12, 9, 16, 38, tzinfo=timezone.utc)
        cases = [
            (805, "Villamassargia", "Via Sant'Antioco", "IVILLA1862", 130, 12.3, 3.8, 15.8, 68, 3.6, "WNW", 7.2, 16.6, 0.20),
            (665, "Sanluri", "Via Carlo Felice", "ISANLU125", 142, 12.0, 6.4, 15.9, 69, 5.5, "W", 6.1, 21.9, 0.0),
            (287, "Carbonia", "Loc. Medau desogus", "ICARBO79", 76, 13.3, 4.2, 18.6, 64, 1.4, "WNW", 2.6, 15.4, 0.0),
            (381, "San Giovanni Suergiu", "Is Langonis", "ISANGI166", 21, 13.5, 1.4, 17.7, 67, 7.4, "NW", 8.5, 19.3, 0.76),
            (383, "Sant'Antioco", "Via Silesu", "ISANTA1262", 24, 14.5, 8.3, 17.6, 74, 15.1, "N", 22.0, 25.6, 0.30),
        ]
        ids = set()
        for key, city, street, pws, elev, temp, low, high, rh, wind, direction, gust, peak, rain in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 17:35:00 (UTC+1) {pws} Dati Forniti da: provider ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 01:00:06 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 16:05:06 '
                        f'Pioggia Giorn. {rain} mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], f'{city} – {street}')
                self.assertEqual(row['last'], '2026-12-09T16:35:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh'], row['rain_today']), (wind, gust, peak, rain))
                self.assertNotIn(row['station_id'], ids)
                ids.add(row['station_id'])
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)
        self.assertEqual(len(ids), 5)


class MeteoCloudSouthernStationsTests(unittest.TestCase):
    def test_corrected_localities_and_native_observations(self):
        now = datetime(2026, 12, 9, 16, 57, tzinfo=timezone.utc)
        cases = [
            (473, "Assemini", "Via Caravaggio", "IASSEM10", "Assemini – Via Caravaggio", 6, 13.2, 2.2, 17.9, 69, 0.0, "WNW", 0.0, 0.0, 0.0),
            (627, "Cagliari", "Piazza Svizzera", "ICAGLI51", "Cagliari – Genneruxi", 14, 13.5, 6.7, 17.6, 71, 13.3, "NNW", 18.0, 29.5, 0.0),
            (651, "Cagliari", "Via Eugenio Montale", "IGUASI1", "Guasila", 212, 11.3, 4.2, 14.5, 73, 20.5, "NW", 27.4, 45.7, 0.41),
            (634, "Capoterra", "Via dei Giacinti", "ISARDEGN67", "Capoterra – Frutti d’Oro", 5, 14.0, 4.3, 15.1, 65, 12.2, "NNW", 27.4, 27.4, 0.0),
            (820, "Maracalagonis", "Strada Provinciale 23", "IGONI2", "Goni – Pranu Muttedu", 550, 10.4, 2.3, 13.8, 76, 20.9, "WNW", 20.9, 27.4, 0.0),
        ]
        for key, city, street, pws, name, elev, temp, low, high, rh, wind, direction, gust, peak, rain in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 17:55:00 (UTC+1) {pws} Dati Forniti da: provider ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 01:00:06 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 16:05:06 '
                        f'Pioggia Giorn. {rain} mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], name)
                self.assertEqual(row['last'], '2026-12-09T16:55:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh'], row['rain_today']), (wind, gust, peak, rain))
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)


class MeteoCloudEasternStationsTests(unittest.TestCase):
    def test_native_observations_and_corrected_names(self):
        now = datetime(2026, 12, 9, 17, 4, tzinfo=timezone.utc)
        cases = [
            (657, "Dorgali", "Strada Statale 125 Orientale Sarda", "IDORGA3", "Dorgali – Concaedonnu", 139, 9.0, 5.9, 14.7, 74, 1.1, "SSE", 1.8, 9.4),
            (821, "Nuoro", "Strada Statale 389 di Buddusò e del Correboi", "INUORO10", "Nuoro – Noddule", 747, 6.2, 2.3, 11.9, 83, 7.2, "WSW", 9.5, 26.1),
            (648, "Ovodda", "Via Grazia Deledda", "IOVODD2", "Ovodda – Murunzone", 720, 6.4, 0.1, 10.0, 84, 0.6, "WSW", 1.1, 7.2),
            (654, "Tertenia", "Sa Focixedda", "ITERTE12", "Tertenia – Sa Focixedda", 19, 13.6, 8.9, 18.1, 60, 1.4, "SE", 1.8, 16.6),
            (656, "Triei", "Via Roma", "ITRIEI2", "Triei – Via Roma", 127, 13.3, 7.0, 17.0, 55, 4.7, "N", 4.7, 16.1),
        ]
        for key, city, street, pws, name, elev, temp, low, high, rh, wind, direction, gust, peak in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 18:00:00 (UTC+1) {pws} Dati Forniti da: Wunderground ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 01:00:06 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 16:05:06 '
                        'Pioggia Giorn. 0.00 mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], name)
                self.assertEqual(row['last'], '2026-12-09T17:00:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh'], row['rain_today']), (wind, gust, peak, 0))
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)


class MeteoCloudOristaneseStationsTests(unittest.TestCase):
    def test_native_observations_and_identity(self):
        now = datetime(2026, 12, 9, 17, 10, tzinfo=timezone.utc)
        cases = [
            (818, "Abbasanta", "Via Salvatore Mannironi", "IABBAS1", "Abbasanta – Via Salvatore Mannironi", 319, 9.7, 1.7, 14.1, 75, 4.7, "ENE", 7.2, 18.3, 0.30),
            (817, "Boroneddu", "Via Maggiore Pietro Toselli", "IBORON13", "Boroneddu – Via Maggiore Pietro Toselli", 216, 10.6, 1.6, 15.0, 69, 0.0, "SSW", 0.0, 18.4, 0.0),
            (647, "Busachi", "Strada Provinciale 71 Perda Ispanu", "IBUSACHI2", "Busachi – Perda Ispanu", 484, 9.3, 7.4, 12.0, 78, 46.7, "NNW", 57.9, 93.3, 0.0),
            (638, "Laconi", "Via della Borgata Santa Sofia", "ISARDEGN75", "Laconi – Santa Sofia", 773, 6.1, -2.5, 10.1, 92, 3.2, "NW", 4.8, 22.5, 0.25),
            (646, "Oristano", "Strada provinciale 60", "IORIST10", "Oristano – Agro", 6, 11.9, 1.3, 16.3, 75, 3.2, "NW", 14.5, 24.1, 0.0),
            (816, "Paulilatino", "Via Nazionale", "IPAULI12", "Paulilatino – Via Nazionale", 290, 10.5, 2.9, 15.3, 72, 11.9, "WNW", 13.4, 26.9, 0.0),
            (815, "Santa Giusta", "Via Enrico Fermi", "ISANTA1334", "Santa Giusta – Via Enrico Fermi", 7, 12.1, 2.2, 16.8, 76, 0.4, "E", 1.8, 13.0, 0.0),
            (811, "Terralba", "Strada 3 Est", "ITERRA299", "Terralba – Pauli Camedda", 7, 12.5, 3.5, 16.3, 70, 2.9, "WSW", 10.8, 21.2, 0.0),
            (814, "Villaurbana", "Via Roma", "IVILLA1937", "Villaurbana – Via Roma", 92, 11.4, 3.9, 15.5, 80, 0.0, "ESE", 0.6, 7.1, 0.0),
        ]
        for key, city, street, pws, name, elev, temp, low, high, rh, wind, direction, gust, peak, rain in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 18:05:00 (UTC+1) {pws} Dati Forniti da: Wunderground ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 01:00:06 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 16:05:06 '
                        f'Pioggia Giorn. {rain} mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], name)
                self.assertEqual(row['last'], '2026-12-09T17:05:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh'], row['rain_today']), (wind, gust, peak, rain))
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)

    def test_unavailable_nughedu_sensor_is_rejected_but_recovers(self):
        now = datetime(2026, 12, 9, 17, 10, tzinfo=timezone.utc)
        page = ('Nughedu Santa Vittoria — Via Ugo Foscolo 516 m s.l.m. '
                '2026-12-09 18:05:02 (UTC+1) INUGHE3 ONLINE '
                'Temperatura 0.0 °C ▼ 0.0 °C 18:05:02 ▲ 12.3 °C 15:10:02 Umidità 0 %')
        with self.assertRaises(ValueError):
            collector.parse_meteocloud(page, 819, now)
        recovered = page.replace('Temperatura 0.0', 'Temperatura 8.0').replace('▼ 0.0', '▼ 3.0').replace('Umidità 0 %', 'Umidità 80 %')
        row = collector.parse_meteocloud(recovered, 819, now)
        self.assertEqual(row['temp'], 8.0)
        self.assertEqual(row['rh'], 80)


class MeteoCloudNorthernStationsTests(unittest.TestCase):
    def test_removed_olbia_marina_is_not_registered(self):
        self.assertNotIn(628, collector.METEOCLOUD_STATIONS)
        self.assertNotIn(628, collector.METEOCLOUD_DISPLAY_NAMES)
        self.assertFalse(any(row[3] == 'ISASSA41' for row in collector.METEOCLOUD_STATIONS.values()))

    def test_native_observations_and_geographic_names(self):
        now = datetime(2026, 12, 9, 17, 21, tzinfo=timezone.utc)
        cases = [
            (631, "Alghero", "Viale Europa", "IALGHE35", "Alghero – Viale Europa", 5, 12.6, 4.9, 15.3, 69, 18.7, "WNW", 22.7, 42.8),
            (641, "Arzachena", "Via Rena", "IARZAC12", "Arzachena – Mascaratu", 152, 9.6, 7.2, 14.8, 81, 0.0, "SW", 0.0, 0.0),
            (822, "Benetutti", "Via Eleonora d'Arborea", "IBENET13", "Benetutti", 378, 9.4, 1.8, 13.2, 73, 5.5, "SSW", 5.5, 25.6),
            (662, "Calangianus", "Strada Provinciale 136", "ICALAN1", "Calangianus – Tondini", 216, 9.4, 6.9, 12.8, 81, 6.8, "WSW", 7.4, 22.2),
            (660, "Olbia", "Strada della Certosa", "IOLBIA36", "Olbia – Punta Protea", 8, 10.9, 9.5, 16.7, 71, 0.4, "WSW", 1.8, 14.8),
            (629, "Olbia", "Via Virgilio", "IOLBIA42", "Olbia – Via Virgilio", 3, 11.2, 6.2, 14.6, 71, 0.0, "E", 0.0, 26.2),
            (644, "Olmedo", "Via Joice Lussu", "IOLMED7", "Olmedo", 53, 11.6, 5.1, 17.0, 70, 10.1, "W", 16.2, 52.6),
            (826, "Osilo", "Via San Valentino", "IOSILO1", "Osilo – San Valentino", 586, 6.5, 6.4, 10.6, 85, 11.4, "SW", 12.2, 23.0),
            (823, "Ozieri", "Vicolo A di Via San Michele", "IOZIER7", "Ozieri – Manneddu", 419, 7.8, 4.5, 12.1, 80, 0.0, "NW", 0.0, 19.8),
        ]
        for key, city, street, pws, name, elev, temp, low, high, rh, wind, direction, gust, peak in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 18:20:00 (UTC+1) {pws} Dati Forniti da: Wunderground ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 07:30:17 ▲ {high} °C 14:30:18 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 16:50:16 '
                        'Pioggia Giorn. 0.00 mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], name)
                self.assertEqual(row['last'], '2026-12-09T17:20:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh']), (wind, gust, peak))
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)
                collector.add_sampled_temperature_extremes([row], {})
                self.assertEqual((row['tmin'], row['tmax']), (low, high))


class MeteoCloudAdditionalNorthernStationsTests(unittest.TestCase):
    def test_native_observations_and_geographic_names(self):
        now = datetime(2026, 12, 9, 17, 26, tzinfo=timezone.utc)
        cases = [
            (825, "Ploaghe", "Strada Provinciale 76 Ploaghe - Fenosu", "IPLOAG1", "Ploaghe – Bilione", 523, 6.8, 3.9, 11.6, 88, 0.0, "N", 0.0, 7.2),
            (632, "Porto Torres", "Via Ludovico Ariosto", "IPORTO448", "Porto Torres – Via Ludovico Ariosto", 22, 12.2, 7.2, 14.9, 69, 17.9, "SSW", 19.0, 30.9),
            (661, "Sant'Antonio di Gallura", "Via santu jacu", "ISANTA1180", "Sant’Antonio di Gallura – San Giacomo", 299, 9.1, 9.1, 12.6, 79, 15.4, "WSW", 17.2, 30.1),
            (642, "Santa Teresa Gallura", "Via James Cook", "ISANTA2106", "Santa Teresa Gallura – Via James Cook", 82, 11.7, 11.1, 15.0, 76, 2.4, "SE", 2.4, 13.7),
            (643, "Valledoria", "Via Guglielmo Marconi", "IBADESI2", "Badesi – Settore ovest", 116, 10.8, 10.7, 14.0, 78, 3.2, "W", 16.1, 38.6),
            (645, "Villanova Monteleone", "Strada Vicinale Sa Serra Rios de Campu Bena 'e Creja", "IVILLA1646", "Villanova Monteleone – Sa Serra", 542, 6.9, 6.8, 10.2, 86, 3.6, "N", 3.6, 16.6),
        ]
        for key, city, street, pws, name, elev, temp, low, high, rh, wind, direction, gust, peak in cases:
            with self.subTest(key=key):
                page = (f'{city} — {street} Italy · Sardegna {elev} m s.l.m. '
                        f'2026-12-09 18:25:00 (UTC+1) {pws} Dati Forniti da: Wunderground ONLINE '
                        f'Temperatura {temp} °C ▼ {low} °C 01:00:00 ▲ {high} °C 13:15:00 '
                        f'Umidità {rh} % Vento {wind} Km/h Dir.Attuale: {direction} '
                        f'Raff.: {gust} Km/h Max Raff.: {peak} Km/h 14:15:00 '
                        'Pioggia Giorn. 0.00 mm Rain Rate: 0.00 mm/h')
                row = collector.parse_meteocloud(page, key, now)
                self.assertEqual(row['name'], name)
                self.assertEqual(row['last'], '2026-12-09T17:25:00+00:00')
                self.assertEqual(row['elev'], elev)
                self.assertEqual((row['temp'], row['tmin'], row['tmax'], row['rh']), (temp, low, high, rh))
                self.assertEqual((row['wind_kmh'], row['gust_kmh'], row['gust_day_max_kmh']), (wind, gust, peak))
                with self.assertRaises(ValueError):
                    collector.parse_meteocloud(page.replace(pws, 'OTHERSTATION'), key, now)
                collector.add_sampled_temperature_extremes([row], {})
                self.assertEqual((row['tmin'], row['tmax']), (low, high))


if __name__ == '__main__':
    unittest.main()
