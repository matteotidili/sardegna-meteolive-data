"""Collect public local-station readings, retaining the provider's observation time."""
import json
import math
import re
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import threading
from pathlib import Path
from zoneinfo import ZoneInfo

DOMUSNOVAS_URL = 'http://domusnovasmeteo.altervista.org/Domusmeteo_attuale.htm'
ALBERTI_URL = 'https://www.weatherlink.com/embeddablePage/show/005f46805f72422cb4fb809dfdda94b9/summary'
GEREMEAS_URL = 'https://www.weatherlink.com/embeddablePage/show/b705697e439146cf9ce467059fbd41d9/summary'
OLBIA_URL = 'https://www.weatherlink.com/embeddablePage/show/7c12f8f5ec584ea193e52eea4a55c0c3/summary'
PORTO_RAFAEL_URL = 'https://www.weatherlink.com/embeddablePage/show/70ab2a521ef347dea1c43d082d591bf8/wide'
LUSEI_URL = 'https://www.weatherlink.com/embeddablePage/show/a4c8319b1ee6449dabdbd71c408a078c/wide'
COLLINAS_URL = 'https://www.weatherlink.com/embeddablePage/show/865c69d0529a4b2d907ab00a67d2935d/signature'
CORALLINA_URL = 'https://www.weatherlink.com/embeddablePage/show/e0be4d8b618a43808d5677a51aa291ea/fullscreen'
UTA_URL = 'https://www.weatherlink.com/embeddablePage/show/323183f7d6e64e1ea34adfbac6e4ba5f/wide'
IGLESIAS_SHARE_URL = 'https://www.ecowitt.net/home/share?authorize=59C96F&device_id=bEFwaHNOMEd0TGRob0pZRStYTldyZz09'
OROSEIMETEO_URL = 'https://oroseimeteo.com/api/stations.php'
# Coordinates/elevations published by OroseiMeteo /api/rete/stazioni.php.
OROSEIMETEO_STATIONS = {
    'orosei': ('Orosei Centro', 40.378, 9.694, 19),
    'calaginepro': ('Calaginepro', 40.448149, 9.785657, 8),
    'funtanas': ('Orosei Funtanas Cortesas', 40.412422, 9.753746, 15),
}
# Panoramicams pages expose an Ecowitt public JSON feed. Multiple camera pages
# reuse each feed; keep one map station per distinct sensor rather than cloning
# the same observation at every camera position. Coordinates are the reference
# camera locations for the associated area and are therefore indicative.
PANORAMICAMS_REQUESTS = threading.BoundedSemaphore(3)

PANORAMICAMS_STATIONS = [
    dict(station_id='panoramicams-sinis', feed='GW1100A-WIFI8F00', area='sinis', name='San Giovanni di Sinis – Panoramicams', lat=39.885152, lon=8.430593, source_url='https://panoramicams.com/san-giovanni-di-sinis/'),
    dict(station_id='panoramicams-porto-pollo', feed='GW1100A-WIFI86B9', area='portopollo', name='Porto Pollo – Panoramicams', lat=41.193837, lon=9.316426, source_url='https://panoramicams.com/porto-pollo-sottovento/'),
    dict(station_id='panoramicams-costa-rei', feed='GW1100A-WIFI855D', area='costarei', name='Costa Rei – Panoramicams', lat=39.265682, lon=9.580918, source_url='https://panoramicams.com/piscina-rei-capo-ferrato/'),
    dict(station_id='panoramicams-sa-barra', feed='GW1100A-WIFI935C', area='sabarra', name='Sant’Antioco – Sa Barra', lat=39.090983, lon=8.440464, source_url='https://panoramicams.com/sa-barra-sant-antioco/'),
    dict(station_id='panoramicams-san-teodoro', feed='GW1100A-WIFI4CD4', area='santeodoro', name='San Teodoro – Panoramicams', lat=40.784039, lon=9.668824, source_url='https://panoramicams.com/la-cinta-san-teodoro/'),
    dict(station_id='panoramicams-la-caletta', feed='GW1100A-WIFI818B', area='lacaletta', name='La Caletta – Panoramicams', lat=40.602164, lon=9.748702, source_url='https://panoramicams.com/la-caletta-siniscola/'),
    dict(station_id='panoramicams-punta-saline', feed='GW1100A-WIFI3299', area='puntasaline', name='Punta Saline – Olbia', lat=40.908131, lon=9.571293, source_url='https://panoramicams.com/punta-saline-olbia/'),
    dict(station_id='panoramicams-capoterra', feed='GW1100A-WIFI3322', area='capoterra', name='Capoterra – La Maddalena', lat=39.146931, lon=9.014834, source_url='https://panoramicams.com/spiaggia-la-maddalena-capoterra/'),
    dict(station_id='panoramicams-olbia', feed='GW1100A-WIFI4E1E', area='olbia', name='Olbia – Panoramicams', lat=40.917368, lon=9.552461, source_url='https://panoramicams.com/golfo-di-olbia/'),
    dict(station_id='panoramicams-alghero', feed='GW1100A-WIFI2FF4', area='alghero', name='Alghero – Mugoni', lat=40.616597, lon=8.204152, source_url='https://panoramicams.com/mugoni-alghero/'),
    dict(station_id='panoramicams-poetto', feed='GW1100A-WIFIB452', area='poetto', name='Cagliari – Poetto', lat=39.201229, lon=9.159600, source_url='https://panoramicams.com/poetto-cagliari/'),
    dict(station_id='panoramicams-stintino', feed='GW1100A-WIFIFECC', area='stintino', name='Stintino – Le Saline', lat=40.903741, lon=8.237674, source_url='https://panoramicams.com/le-saline-stintino/'),
    dict(station_id='panoramicams-la-conia', feed='GW1100A-WIFI0928', area='laconia', name='Cannigione – La Conia', lat=41.124833, lon=9.437239, source_url='https://panoramicams.com/la-conia-golfo-di-arzachena/'),
]
QUARTUMETEO_URL = 'https://quartuweather.altervista.org/'
DESULO_URL = 'https://www.bakumeteo.it/desulo/wltab6b.php'
TONARA_URL = 'https://www.tonarameteo.it/'
LACONI_URL = 'https://www.laconimeteo.it/wxindex.php'
SERRAMANNA_URL = 'https://www.serramannameteo.it/index.htm'
MEANA_URL = 'https://www.meanasardometeo.it/'
NOLZA_URL = 'https://www.oroseimeteo.it/stazioni/nolza/wltab6b.php'
SANTELIAS_URL = 'https://stazioni.oroseimeteo.it/Santelias/wltab6buvrad.php'
OUTPUT = Path('data/local_stations.json')


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, text):
        if not self.hidden and text.strip():
            self.parts.append(text.strip())


def parse_domusnovas(page):
    parser = PageText()
    parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split())
    stamp = re.search(r'Dati aggiornati alle ore (\d{1,2}:\d{2}) del (\d{2}/\d{2}/\d{2})\b', text)
    if not stamp:
        raise ValueError('Domusnovas: missing observation time')
    observed = datetime.strptime(f'{stamp[2]} {stamp[1]}', '%d/%m/%y %H:%M').replace(tzinfo=ZoneInfo('Europe/Rome'))

    def number(label, unit=None):
        pattern = label + r'\s*([+-]?\d+(?:[.,]\d+)?)' + (r'\s*' + unit if unit else '')
        match = re.search(pattern, text, re.I)
        return float(match[1].replace(',', '.')) if match else None

    direction = re.search(r'Direzione del vento\s*([NSEWO]{1,3})\b', text, re.I)
    compass = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']
    direction = direction[1].upper().replace('O', 'W') if direction else None
    temperature = number(r'Temperatura', '°C')
    if temperature is None or not -60 <= temperature <= 65:
        raise ValueError('Domusnovas: missing or invalid temperature')
    return dict(
        station_id='domusnovas-meteo', name='Domusnovas Meteo',
        lat=39.3167, lon=8.65, elev=138,
        last=observed.astimezone(timezone.utc).isoformat(),
        source_url=DOMUSNOVAS_URL,
        observation_type='Domusnovas Meteo · Davis Vantage Pro2 Wireless',
        temp=temperature, tmin=number('MIN', '°C'), tmax=number('MAX', '°C'),
        rh=number(r"Umidit[aà]['’]?", '%'),
        pressure_hpa=number('Pressione', 'hPa'),
        wind_kmh=number(r"Velocit[aà]['’]? del vento", 'km/hr'),
        wind_dir=compass.index(direction) * 22.5 if direction in compass else None,
        gust_kmh=number(r'Max Vento\s*(?:[NSEWO]+\s*)?a', 'km/hr'),
        rain_today=number('Precipitazione Oggi', 'mm'),
        rain_rate=number(r"Intensit[aà]['’]? pioggia", 'mm/hr'),
        rain_48h=None,
    )


def number_value(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, str):
            value = value.strip().replace('\u00a0', '').replace(' ', '')
            if ',' in value and '.' in value:
                if value.rfind(',') > value.rfind('.'):
                    value = value.replace('.', '').replace(',', '.')
                else:
                    value = value.replace(',', '')
            else:
                value = value.replace(',', '.')
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def metric_value(record, kind):
    value = number_value(record.get('convertedValue'))
    unit = str(record.get('unitLabel') or '').replace(' ', '').replace('°', '').lower()
    if value is None:
        return None
    if kind == 'rain_rate' and record.get('sensorDataTypeId') == 615 and unit in ('mm', 'in', 'inch'):
        unit += '/h'
    if kind == 'temperature':
        return value if unit == 'c' else round((value - 32) * 5 / 9, 1) if unit == 'f' else None
    factors = {
        'humidity': {'%': 1},
        'wind': {'km/h': 1, 'km/hr': 1, 'mph': 1.609344, 'm/s': 3.6, 'knots': 1.852, 'knot': 1.852, 'kt': 1.852, 'kts': 1.852, 'kn': 1.852},
        'pressure': {'hpa': 1, 'mb': 1, 'mbar': 1, 'inhg': 33.8638867, 'mmhg': 1.3332239},
        'rain': {'mm': 1, 'in': 25.4, 'inch': 25.4, '"': 25.4},
        'rain_rate': {'mm/h': 1, 'mm/hr': 1, 'in/h': 25.4, 'in/hr': 25.4, '"/h': 25.4, '"/hr': 25.4},
    }
    factor = factors.get(kind, {}).get(unit)
    return round(value * factor, 1) if factor is not None else None


def weatherlink_time(value):
    value = number_value(value)
    if value is None or value <= 0:
        raise ValueError('WeatherLink: missing observation timestamp')
    return datetime.fromtimestamp(value / 1000 if value > 100_000_000_000 else value, timezone.utc)


def parse_alberti(payload, station=None):
    if not isinstance(payload, dict) or payload.get('noAccess'):
        raise ValueError('Alberti: public observations unavailable')
    observed = weatherlink_time(payload.get('lastReceived'))
    current = {r.get('sensorDataName', '').casefold(): r for r in payload.get('currConditionValues', [])}
    daily = {r.get('sensorDataName', '').casefold(): r for r in payload.get('highLowValues', [])}
    def field(name, kind):
        return metric_value(current.get(name.casefold(), {}), kind)
    def extreme(name, kind):
        recorded_time = number_value(daily.get((name + ' Time').casefold(), {}).get('value'))
        # Legacy WeatherLink stations report daily extreme times as HHMM (1344 = 13:44),
        # whereas newer consoles use Unix timestamps. Only timestamps carry a date.
        is_clock = recorded_time is not None and recorded_time == int(recorded_time) and 0 <= recorded_time <= 2359 and recorded_time % 100 < 60
        if recorded_time is not None and recorded_time > 0 and not is_clock and weatherlink_time(recorded_time).astimezone(ZoneInfo('Europe/Rome')).date() != observed.astimezone(ZoneInfo('Europe/Rome')).date():
            return None
        return metric_value(daily.get(name.casefold(), {}), kind)
    temperature = field('Temp', 'temperature')
    if temperature is None and station and 'temp' not in current:
        pressure = field('Barometer', 'pressure')
        if pressure is not None and 850 <= pressure <= 1100:
            # Console alive while the outdoor sensor suite is disconnected.
            return dict(**station, last=observed.isoformat(), pressure_hpa=pressure,
                        acquisition_status='pressure_only', temp=None, tmin=None, tmax=None,
                        rh=None, wind_kmh=None, wind_dir=None, gust_kmh=None,
                        rain_rate=None, rain_today=None, rain_48h=None)
    if temperature is None or not -60 <= temperature <= 65:
        raise ValueError('Alberti: missing or invalid outdoor temperature')
    rain = next((r for r in payload.get('aggregatedValues', []) if r.get('sensorDataName') == 'Rain'), {})
    rain_today = metric_value({'convertedValue': rain.get('convertedValues', {}).get('DAY'), 'unitLabel': rain.get('unitLabel')}, 'rain')
    # The embed itself uses raw degrees here; convertedValue can contain a sector-conversion artefact.
    direction = number_value(current.get('wind direction', {}).get('value'))
    row = dict(
        station_id='liceo-alberti-cagliari', name='Cagliari – Liceo Alberti',
        lat=39.208, lon=9.12, elev=5,
        last=observed.isoformat(), source_url=ALBERTI_URL,
        observation_type='Liceo Alberti Cagliari · Davis Vantage Pro2 Wireless · WeatherLink pubblico',
        temp=temperature, tmin=extreme('Low Temp', 'temperature'), tmax=extreme('High Temp', 'temperature'),
        rh=field('Hum', 'humidity'), pressure_hpa=field('Barometer', 'pressure'),
        wind_kmh=field('Wind Speed', 'wind'), wind_dir=direction if direction is not None and 0 <= direction <= 360 else None,
        gust_kmh=extreme('High Wind Speed', 'wind'),
        rain_today=rain_today, rain_rate=field('Rain Rate', 'rain_rate'), rain_48h=None,
    )

    # Reject gross sensor/reset artefacts (e.g. a daily minimum -28.5°C
    # alongside a current temperature of 20.5°C), keeping other measures.
    for key in ('tmin', 'tmax'):
        value = row[key]
        if value is not None and (abs(value - temperature) > 30 or (key == 'tmin' and value > temperature + 0.2) or (key == 'tmax' and value < temperature - 0.2)):
            row[key] = None
    if station:
        row.update(station)
    return row


def fetch_domusnovas():
    with urllib.request.urlopen(DOMUSNOVAS_URL, timeout=40) as response:
        # The legacy Davis page uses Latin-1 (degree signs and Italian accents).
        page = response.read().decode(response.headers.get_content_charset() or 'latin-1')
    return parse_domusnovas(page)


def fetch_weatherlink(url, identity, station=None):
    with urllib.request.urlopen(url, timeout=40) as response:
        page = response.read().decode('utf-8')
    name = re.search(r'wl\._systemName\s*=\s*"([^"]+)"', page)
    token = re.search(r'wl\._deviceUrlToken\s*=\s*"([a-f0-9]{32})"', page)
    if not name or not all(part in name[1].casefold() for part in identity) or not token:
        raise ValueError('Alberti: public embed identity changed or unavailable')
    # Follow only the public summary request advertised by this embeddable page.
    # No WeatherLink account, private API or credentials are used.
    with urllib.request.urlopen('https://www.weatherlink.com/embeddablePage/summaryData/' + token[1], timeout=40) as response:
        return parse_alberti(json.load(response), station)


def fetch_alberti():
    return fetch_weatherlink(ALBERTI_URL, ('alberti', 'cagliari'))


def fetch_uta():
    # Owner-authorized WeatherLink share; location from public WU IUTA8 PWS Info.
    return fetch_weatherlink(UTA_URL, ('uta',), dict(
        station_id='uta-weatherlink', name='Uta',
        lat=39.285, lon=8.952, elev=2, source_url=UTA_URL,
        observation_type='Uta · Davis Vantage Vue Wireless · WeatherLink pubblico (IUTA8)',
    ))


def fetch_geremeas():
    # Public station location: MeteoNetwork srd040 Geremeas Country Club.
    return fetch_weatherlink(GEREMEAS_URL, ('geremeas', 'sardegna'), dict(
        station_id='geremeas-weatherlink', name='Geremeas',
        lat=39.164, lon=9.386, elev=10, source_url=GEREMEAS_URL,
        observation_type='Geremeas · Davis Vantage Pro2 Wireless · WeatherLink pubblico',
    ))


def fetch_olbia():
    # Position supplied by the user's WeatherLink shared map for Olbia.
    return fetch_weatherlink(OLBIA_URL, ('olbia', 'meteo'), dict(
        station_id='olbia-weatherlink', name='Olbia Meteo',
        lat=40.92269, lon=9.52219, elev=None, source_url=OLBIA_URL,
        observation_type='Olbia Meteo · WeatherLink pubblico',
    ))


def fetch_porto_rafael():
    # Position confirmed by the user's WeatherLink shared map.
    return fetch_weatherlink(PORTO_RAFAEL_URL, ('porto', 'rafael'), dict(
        station_id='porto-rafael-weatherlink', name='Porto Rafael',
        lat=41.181923, lon=9.380664, elev=None, source_url=PORTO_RAFAEL_URL,
        observation_type='Porto Rafael · WeatherLink pubblico',
    ))


def fetch_lusei():
    # Position confirmed by the shared map; elevation from the station operator.
    return fetch_weatherlink(LUSEI_URL, ('monte', 'lusei'), dict(
        station_id='monte-lusei-weatherlink', name='Monte Lusei',
        lat=39.807163, lon=9.326586, elev=1116, source_url=LUSEI_URL,
        observation_type='Monte Lusei · WeatherLink pubblico',
    ))


def fetch_collinas():
    # Position confirmed by the user's WeatherLink shared map.
    return fetch_weatherlink(COLLINAS_URL, ('collinas',), dict(
        station_id='collinas-weatherlink', name='Collinas',
        lat=39.63833, lon=8.84326, elev=None, source_url=COLLINAS_URL,
        observation_type='Collinas · WeatherLink pubblico',
    ))


def fetch_corallina():
    # Position confirmed by the user's WeatherLink shared map.
    return fetch_weatherlink(CORALLINA_URL, ('marina', 'costa', 'corallina'), dict(
        station_id='costa-corallina-weatherlink', name='Marina di Costa Corallina',
        lat=40.882806, lon=9.626597, elev=None, source_url=CORALLINA_URL,
        observation_type='Marina di Costa Corallina · WeatherLink pubblico',
    ))


def parse_iglesias_share(payload, received, station=None):
    if not isinstance(payload, dict) or str(payload.get('errcode')) != '0':
        raise ValueError('Ecowitt shared observations unavailable')
    groups = payload.get('data') or {}
    def record(group, field):
        return (groups.get(group) or {}).get('data', {}).get(field, {})
    def value(group, field, kind):
        entry = record(group, field)
        unit = str(entry.get('unit') or '').replace('℃', '°C').replace('℉', '°F')
        return metric_value(dict(convertedValue=entry.get('value'), unitLabel=unit), kind)
    # Use the outdoor sensor's reported local minute, never acquisition time or
    # the dashboard-wide timespan (another sensor can update independently).
    stamp = str(record('temp', 'tempf').get('time') or '')
    match = re.fullmatch(r'(Today|Yesterday) (\d{1,2}):(\d{2})', stamp)
    if not match:
        raise ValueError('Ecowitt outdoor observation timestamp unavailable')
    day = received.astimezone(ZoneInfo('Europe/Rome')).date()
    if match[1] == 'Yesterday':
        day -= timedelta(days=1)
    observed = datetime(day.year, day.month, day.day, int(match[2]), int(match[3]), tzinfo=ZoneInfo('Europe/Rome')).astimezone(timezone.utc)
    if observed > received + timedelta(minutes=5):
        raise ValueError('Ecowitt outdoor observation timestamp in future')
    temp = value('temp', 'tempf', 'temperature')
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Ecowitt outdoor temperature unavailable')
    same_day = observed.astimezone(ZoneInfo('Europe/Rome')).date() == received.astimezone(ZoneInfo('Europe/Rome')).date()
    direction = number_value(record('wind', 'winddir').get('value'))
    row = dict(
        station_id='iglesias-marco-polo-ecowitt',
        name='Iglesias – Via Marco Polo (pos. indicativa)',
        lat=39.3008623, lon=8.5586961, elev=None,
        location_precision='street', location_source='OpenStreetMap: Via Marco Polo; civico 12 non verificato',
        source_url=IGLESIAS_SHARE_URL, last=observed.isoformat(),
        observation_type='Ecowitt pubblico · sensori esterni · posizione indicativa lungo la via',
        temp=temp,
        tmin=value('temp', 'min_daily_tempf', 'temperature') if same_day else None,
        tmax=value('temp', 'max_daily_tempf', 'temperature') if same_day else None,
        rh=value('temp', 'humidity', 'humidity'),
        wind_kmh=value('wind', 'windspeedmph', 'wind'),
        wind_dir=direction if direction is not None and 0 <= direction <= 360 else None,
        gust_kmh=value('wind', 'max_daily_windgustmph', 'wind') if same_day else None,
        pressure_hpa=value('pressure', 'baromrelin', 'pressure'),
        rain_today=value('rain', 'dailyrainin', 'rain') if same_day else None,
        rain_rate=value('rain', 'rainratein', 'rain_rate'), rain_48h=None,
    )
    if station is not None:
        row.update(station)
    return row


def fetch_ecowitt_public_share(url, station=None):
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    # Read-only request used by the public share page, not the account API.
    request = urllib.request.Request('https://www.ecowitt.net/index/home',
        data=urllib.parse.urlencode(params).encode(),
        headers={'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'})
    with urllib.request.urlopen(request, timeout=40) as response:
        received = parsedate_to_datetime(response.headers['Date']) if response.headers.get('Date') else datetime.now(timezone.utc)
        return parse_iglesias_share(json.load(response), received, station)


def fetch_iglesias():
    return fetch_ecowitt_public_share(IGLESIAS_SHARE_URL)


METEONOVAS_PROFILE = 'https://app.weathercloud.net/d1944423876#profile'
METEONOVAS_SHARE = 'https://www.ecowitt.net/home/share?authorize=X4J1PE'
METEONOVAS_METADATA = dict(
    station_id='domusnovas-meteonovas-ecowitt', name='Domusnovas – MeteoNovas',
    lat=39.327500, lon=8.648056, elev=154,
    sensor_elevation_m=164, sensor_height_m=10,
    location_precision='provider_reported', location_source=METEONOVAS_PROFILE,
    source_url=METEONOVAS_SHARE,
    observation_type='MeteoNovas · Ecowitt pubblico · WS90, quota sito 154 m; sensore dichiarato a 164 m',
)


def fetch_meteonovas():
    row = fetch_ecowitt_public_share(METEONOVAS_SHARE, METEONOVAS_METADATA)
    if datetime.now(timezone.utc) - parse_datetime(row['last']) > timedelta(minutes=90):
        raise ValueError('MeteoNovas: outdoor observation too old')
    return row


def parse_oroseimeteo(payload, key):
    if key not in OROSEIMETEO_STATIONS:
        raise ValueError('OroseiMeteo station not enabled')
    if not isinstance(payload, dict) or payload.get('ok') is not True:
        raise ValueError('OroseiMeteo public observations unavailable')
    raw = payload.get('stations', {}).get(key)
    if not isinstance(raw, dict):
        raise ValueError('OroseiMeteo station unavailable')
    name, lat, lon, elev = OROSEIMETEO_STATIONS[key]
    if raw.get('name') != name:
        raise ValueError('OroseiMeteo station identity changed')
    observed = datetime.strptime(raw['updated_at'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('Europe/Rome'))
    generated = datetime.fromisoformat(payload['generated_at'].replace('Z', '+00:00'))
    if generated.tzinfo is None:
        raise ValueError('OroseiMeteo dataset timezone unavailable')
    current_day = observed.date() == generated.astimezone(ZoneInfo('Europe/Rome')).date()
    temp = number_value(raw.get('temperature'))
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('OroseiMeteo outdoor temperature unavailable')
    def number(field):
        return number_value(raw.get(field))
    direction = number('wind_dir_deg')
    return dict(
        station_id='oroseimeteo-' + key, name=name,
        lat=lat, lon=lon, elev=elev,
        last=observed.astimezone(timezone.utc).isoformat(),
        source_url='https://oroseimeteo.com/stazioni.php',
        observation_type='OroseiMeteo · ' + str(raw.get('detail') or 'rete locale'),
        temp=temp, tmin=number('temp_min') if current_day else None,
        tmax=number('temp_max') if current_day else None,
        rh=number('humidity'), pressure_hpa=number('pressure'),
        wind_kmh=number('wind_speed'),
        wind_dir=direction if direction is not None and 0 <= direction <= 360 else None,
        gust_kmh=number('gust_day') if current_day else None,
        rain_today=number('rain_day') if current_day else None,
        rain_rate=number('rain_rate'), rain_48h=None,
    )


@lru_cache(maxsize=1)
def oroseimeteo_payload():
    # One public request for all four stations per collector invocation.
    with urllib.request.urlopen(OROSEIMETEO_URL, timeout=40) as response:
        return json.load(response)


def fetch_oroseimeteo(key):
    return parse_oroseimeteo(oroseimeteo_payload(), key)


def parse_quartumeteo(current, extremes):
    if not isinstance(current, dict):
        raise ValueError('QuartuMeteo observations unavailable')
    observed = datetime.fromisoformat(str(current.get('timestamp') or '').replace('Z', '+00:00'))
    if observed.tzinfo is None:
        raise ValueError('QuartuMeteo observation timezone unavailable')
    def number(payload, key):
        value = number_value(payload.get(key))
        return round(value, 1) if value is not None else None
    temp = number(current, 'outsideTempC')
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('QuartuMeteo outdoor temperature unavailable')
    try:
        extreme_time = datetime.fromisoformat(str(extremes.get('timestamp') or '').replace('Z', '+00:00'))
        daily_valid = extreme_time.tzinfo is not None and extreme_time.astimezone(ZoneInfo('Europe/Rome')).date() == observed.astimezone(ZoneInfo('Europe/Rome')).date()
    except (AttributeError, TypeError, ValueError):
        daily_valid = False
    direction = number(current, 'windDirectionDeg')
    # Coordinates and 15m elevation from the operator-linked AWEKAS station 10101.
    return dict(
        station_id='quartu-quartumeteo', name='Quartu Sant’Elena – QuartuMeteo',
        lat=39.2333333333, lon=9.1833333333, elev=15,
        source_url=QUARTUMETEO_URL, last=observed.astimezone(timezone.utc).isoformat(),
        observation_type='QuartuMeteo.it · Davis Vantage Pro2 Wireless · dati pubblici del gestore',
        temp=temp,
        tmin=number(extremes, 'dayLowOutsideTempC') if daily_valid else None,
        tmax=number(extremes, 'dayHighOutsideTempC') if daily_valid else None,
        rh=number(current, 'outsideHumidityPct'),
        pressure_hpa=number(current, 'barometerHpa'),
        wind_kmh=number(current, 'windSpeedKmh'),
        wind_dir=direction if direction is not None and 0 <= direction <= 360 else None,
        gust_kmh=number(extremes, 'dayHighWindGustKmh') if daily_valid else None,
        rain_today=number(current, 'dayRainMm'), rain_rate=number(current, 'rainRateMmPerHour'),
        rain_48h=None,
    )


def fetch_quartumeteo():
    with urllib.request.urlopen(QUARTUMETEO_URL + 'current.json', timeout=40) as response:
        current = json.load(response)
    try:
        with urllib.request.urlopen(QUARTUMETEO_URL + 'day-extremes.json', timeout=40) as response:
            extremes = json.load(response)
    except (OSError, ValueError):
        extremes = {}
    return parse_quartumeteo(current, extremes)


def parse_desulo(page, station=None):
    parser = PageText()
    parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split())
    stamp = re.search(r'Dati aggiornati il (\d{2}/\d{2}/\d{2}) alle ore (\d{1,2})[.:](\d{2})(?::(\d{2}))?', text)
    if not stamp:
        raise ValueError('Desulo observation time unavailable')
    observed = datetime.strptime(f'{stamp[1]} {stamp[2]}:{stamp[3]}:{stamp[4] or "00"}', '%d/%m/%y %H:%M:%S').replace(tzinfo=ZoneInfo('Europe/Rome'))
    def number(label, unit):
        found = re.search(label + r'\s*([+-]?\d[\d.,]*)\s*' + unit, text, re.I)
        return number_value(found[1]) if found else None
    temp = number('Temperatura:', '°C')
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Desulo outdoor temperature unavailable')
    extremes = re.search(r'Estremi Oggi:\s*([+-]?\d+(?:[.,]\d+)?)\s*°C\s*\(\s*\d{1,2}[.:]\d{2}\s*\)\s*([+-]?\d+(?:[.,]\d+)?)\s*°C', text)
    wind = re.search(r'Velocit[aà] attuale:\s*[+-]?\d+(?:[.,]\d+)?\s*Km/h\s*(?:da\s+)?([NSEWO]{1,3})\b', text, re.I)
    compass = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']
    direction = wind[1].upper().replace('O', 'W') if wind else None
    # Coordinates/elevation: Sardegna Clima station Desulo (NU), id 64.
    row = dict(
        station_id='desulo-bakumeteo', name='Desulo',
        lat=40.0157, lon=9.2311, elev=945,
        source_url=DESULO_URL, last=observed.astimezone(timezone.utc).isoformat(),
        observation_type='Sardegna Clima · Desulo 945 m',
        temp=temp, tmin=number_value(extremes[2]) if extremes else None,
        tmax=number_value(extremes[1]) if extremes else None,
        rh=number('Umidit[aà]:', '%'), pressure_hpa=number('Pressione:', 'hPa'),
        wind_kmh=number('Velocit[aà] attuale:', 'Km/h'),
        wind_dir=compass.index(direction) * 22.5 if direction in compass else None,
        gust_kmh=number('Raffica giornaliera:', 'Km/h'),
        rain_today=number('Pioggia giorno:', 'mm'),
        rain_rate=number('Intensit[aà]:', 'mm/h'), rain_48h=None,
    )

    if station:
        row.update(station)
    return row


def fetch_desulo():
    for attempt in range(2):
        try:
            with urllib.request.urlopen(DESULO_URL, timeout=40) as response:
                raw = response.read()
            break
        except urllib.error.URLError:
            if attempt:
                raise
    try:
        page = raw.decode('utf-8')
    except UnicodeDecodeError:
        page = raw.decode('latin-1')
    return parse_desulo(page)


def public_json(url):
    with urllib.request.urlopen(url, timeout=40) as response:
        return json.load(response)


def public_html(url):
    with urllib.request.urlopen(url, timeout=40) as response:
        raw = response.read()
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return raw.decode('latin-1')


def compass_degrees(text):
    labels = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']
    text = str(text or '').strip().upper().replace('O', 'W')
    return labels.index(text) * 22.5 if text in labels else None


BITTI_URL = 'https://meteobitti.altervista.org/wxindex.php'
SARDEGNA_CLIMA_TABLE_URL = 'https://www.sardegna-clima.it/applicazioni/tableSardClima_totale_tmp.php'


class StationTableRows(HTMLParser):
    """Preserve empty cells and column boundaries in public HTML tables."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.row = []
            self.cell = None
        elif tag in ('td', 'th') and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.row is not None and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split()))
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.rows.append(self.row)
            self.row = None
            self.cell = None


def parse_bitti(page, now=None):
    """Read Bitti only, with source-reported daily extrema and original time."""
    parser = StationTableRows()
    parser.feed(page)
    expected = ['Stazione', 'Quota', 'Data', 'Temp [C]', 'Min [C]', 'Max [C]',
                'Ur [%]', 'Dp [C]', 'Vento [km/h]', 'Dir', 'Raffica [km/h]',
                'Pg [mm]', 'Pm [mm]']
    if not any([re.sub(r'\s+', '', x).casefold() for x in row] ==
               [re.sub(r'\s+', '', x).casefold() for x in expected]
               for row in parser.rows):
        raise ValueError('Sardegna Clima: unrecognized table columns')
    matches = [row for row in parser.rows if row and
               re.fullmatch(r'Bitti\s*\(NU\)', row[0], re.I)]
    if len(matches) != 1 or len(matches[0]) != len(expected):
        raise ValueError('Bitti: unique station row unavailable')
    row = matches[0]
    if number_value(row[1]) != 550:
        raise ValueError('Bitti: station elevation changed')
    observed = datetime.strptime(row[2], '%Y-%m-%d %H:%M:%S').replace(
        tzinfo=ZoneInfo('Europe/Rome')).astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    if observed > now + timedelta(minutes=5) or now - observed > timedelta(minutes=90):
        raise ValueError('Bitti: observation timestamp outside freshness window')
    def bounded(index, lo, hi):
        value = number_value(row[index])
        return value if value is not None and lo <= value <= hi else None
    temp = bounded(3, -60, 65)
    if temp is None:
        raise ValueError('Bitti: outdoor temperature unavailable')
    tmin, tmax = bounded(4, -60, 65), bounded(5, -60, 65)
    if tmin is not None and tmin > temp + 0.2:
        tmin = None
    if tmax is not None and tmax < temp - 0.2:
        tmax = None
    # The source station dashboard identifies the table gust as daily maximum.
    gust = bounded(10, 0, 360)
    # Coordinates are the Linea Meteo station 936 metadata, not ARPAS Bitti.
    return dict(station_id='bitti-sardegna-clima', name='Bitti',
                lat=40.491667, lon=9.398611, elev=550,
                source_url=BITTI_URL, data_source_url=SARDEGNA_CLIMA_TABLE_URL,
                observation_type='Meteo Bitti · Sardegna Clima · Davis Vantage Vue',
                location_precision='provider_reported',
                last=observed.isoformat(), temp=temp, tmin=tmin, tmax=tmax,
                rh=bounded(6, 0, 100), dewpoint=bounded(7, -80, 65),
                wind_kmh=bounded(8, 0, 250), wind_dir=compass_degrees(row[9]),
                gust_kmh=gust, gust_day_max_kmh=gust,
                gust_day_source='provider_reported_daily' if gust is not None else None,
                rain_today=bounded(11, 0, 2000), rain_rate=None, rain_48h=None,
                pressure_hpa=None)


def fetch_bitti():
    # Sardegna Clima returns HTTP 403 to the default urllib User-Agent; use a
    # normal browser-style UA for this public, read-only station table.
    request = urllib.request.Request(SARDEGNA_CLIMA_TABLE_URL, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive/1.0)',
        'Accept': 'text/html',
        'Referer': BITTI_URL,
    })
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read()
        charset = response.headers.get_content_charset() or 'utf-8'
    try:
        page = raw.decode(charset)
    except UnicodeDecodeError:
        page = raw.decode('latin-1')
    return parse_bitti(page)


def parse_tonara(p):
    observed = datetime.fromisoformat(p['updatedAt'].replace('Z', '+00:00'))
    if observed.tzinfo is None:
        raise ValueError('Tonara observation timezone unavailable')
    temp = number_value(p.get('tempC'))
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Tonara outdoor temperature unavailable')
    def n(k): return number_value(p.get(k))
    # Operator's station sheet: 40°01'28 N, 09°10'19 E, 910m.
    # The homepage's JSON-LD geo describes a different town and is not used.
    return dict(station_id='tonarameteo', name='Tonara – TonaraMeteo',
        lat=40.0244444444, lon=9.1719444444, elev=910,
        last=observed.astimezone(timezone.utc).isoformat(), source_url=TONARA_URL,
        observation_type='TonaraMeteo · osservazioni pubbliche del gestore',
        temp=temp, tmin=n('tempMinToday'), tmax=n('tempMaxToday'), rh=n('humidity'),
        pressure_hpa=n('pressureHpa'), wind_kmh=n('windKmh'), wind_dir=n('windDirDeg'),
        gust_kmh=n('gustKmh'), rain_today=n('rainToday'), rain_rate=n('rainRateMmH'), rain_48h=None)


def fetch_tonara():
    return parse_tonara(public_json(TONARA_URL + 'api/weather.php'))


def parse_laconi(page):
    parser = PageText(); parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split())
    stamp = re.search(r'Dati ricevuti\s*:\s*@?\s*(\d{2}/\d{2}/\d{4})\s*(\d{1,2}:\d{2})', text)
    if not stamp:
        raise ValueError('Laconi observation timestamp unavailable')
    observed = datetime.strptime(f'{stamp[1]} {stamp[2]}', '%d/%m/%Y %H:%M').replace(tzinfo=ZoneInfo('Europe/Rome'))
    def n(pattern):
        match = re.search(pattern, text, re.I)
        return number_value(match[1]) if match else None
    temp = n(r'Temperatura:\s*([+-]?[\d.,]+)\s*°C')
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Laconi outdoor temperature unavailable')
    wind = re.search(r'Vento:\s*([NSEWO]{1,3})\s*([\d.,]+)\s*km/h', text)
    extreme = re.search(r'Oggi Ieri Max:\s*([+-]?[\d.,]+)\s*°C.*?Min:\s*([+-]?[\d.,]+)\s*°C', text)
    # Coordinates/elevation from the operator's wxabout.php station sheet.
    return dict(station_id='laconimeteo', name='Laconi – LaconiMeteo',
        lat=39.8530555556, lon=9.0486111111, elev=512,
        source_url=LACONI_URL, last=observed.astimezone(timezone.utc).isoformat(),
        observation_type='LaconiMeteo · Davis Vantage Pro2 · dati del gestore',
        temp=temp, tmin=number_value(extreme[2]) if extreme else None,
        tmax=number_value(extreme[1]) if extreme else None,
        rh=n(r'Umidità:\s*([\d.,]+)\s*%'), pressure_hpa=n(r'Barometro:\s*([\d.,]+)\s*hPa'),
        wind_kmh=number_value(wind[2]) if wind else None, wind_dir=compass_degrees(wind[1]) if wind else None,
        gust_kmh=n(r'Oggi:\s*([\d.,]+)\s*km/h'), rain_today=n(r'Pioggia odierna:\s*([\d.,]+)\s*mm'),
        rain_rate=n(r'Accumulo \(/hr\):\s*([\d.,]+)\s*mm'), rain_48h=None)


def fetch_laconi():
    return parse_laconi(public_html(LACONI_URL))


CHIA_URL = 'https://meteochia.altervista.org/index.php'
CHIA_CLIMATE_URL = 'https://meteochia.altervista.org/climatedataout.html'


def parse_chia(page, now=None):
    """Weather Display dashboard: use observation date and native daily extremes."""
    parser = PageText()
    parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split()).replace('Â°', '°')
    if not re.search(r'DIRETTA METEO DA CHIA\b', text, re.I):
        raise ValueError('Chia station identity unavailable')
    stamp = re.search(r'Dati ricevuti\s*:\s*@?\s*(\d{2}/\d{2}/\d{4})\s*(\d{1,2}:\d{2})', text, re.I)
    if not stamp:
        raise ValueError('Chia observation timestamp unavailable')
    local = datetime.strptime(f'{stamp[1]} {stamp[2]}', '%d/%m/%Y %H:%M').replace(tzinfo=ZoneInfo('Europe/Rome'))
    observed = local.astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    if observed > now + timedelta(minutes=5) or now - observed > timedelta(minutes=90):
        raise ValueError('Chia outdoor observation outside freshness window')
    def n(pattern, lo, hi):
        m = re.search(pattern, text, re.I)
        v = number_value(m[1]) if m else None
        return v if v is not None and lo <= v <= hi else None
    temp = n(r'Temperatura:\s*([+-]?[\d.,]+)\s*°C', -60, 65)
    if temp is None:
        raise ValueError('Chia outdoor temperature unavailable')
    extreme = re.search(r'Oggi\s+Ieri\s+Max:\s*([+-]?[\d.,]+)\s*°C.*?Min:\s*([+-]?[\d.,]+)\s*°C', text, re.I)
    tmax = number_value(extreme[1]) if extreme else None
    tmin = number_value(extreme[2]) if extreme else None
    if tmin is not None and not -60 <= tmin <= temp + 0.2:
        tmin = None
    if tmax is not None and not temp - 0.2 <= tmax <= 65:
        tmax = None
    wind = re.search(r'Vento:\s*([NSEWO]{1,3})\s*([\d.,]+)\s*km/h', text, re.I)
    speed = number_value(wind[2]) if wind else None
    if speed is not None and not 0 <= speed <= 250:
        speed = None
    # In the original dashboard the current gust and the daily peak are separate.
    peak = re.search(r'Oggi:\s*([\d.,]+)\s*(?:km/h\s*)?(\d{1,2}:\d{2})\s+Raffica mese:', text, re.I)
    peak_value = number_value(peak[1]) if peak else None
    if peak_value is not None and not 0 <= peak_value <= 360:
        peak_value = None
    gust = n(r'Raffica:\s*([\d.,]+)\s*km/h', 0, 360)
    # Native daily values belong to the day of the source timestamp, not fetch time.
    same_day = local.date() == now.astimezone(ZoneInfo('Europe/Rome')).date()
    return dict(
        station_id='chia-meteochia', name='Chia – MeteoChia',
        lat=38 + 55/60, lon=8 + 53/60, elev=55,
        location_precision='approximate', location_source=CHIA_CLIMATE_URL,
        source_url=CHIA_URL, last=observed.isoformat(),
        observation_type='MeteoChia · Davis Vantage Vue · Weather Display · coordinate indicative (1 minuto d’arco)',
        temp=temp, tmin=tmin if same_day else None, tmax=tmax if same_day else None,
        rh=n(r'Umidit(?:à|Ã\s* |a):\s*([\d.,]+)\s*%', 0, 100),
        dewpoint=n(r'P\.to Rugiada:\s*([+-]?[\d.,]+)\s*°C', -80, 65),
        pressure_hpa=n(r'Barometro:\s*([\d.,]+)\s*hPa', 850, 1100),
        wind_kmh=speed, wind_dir=compass_degrees(wind[1]) if wind else None,
        gust_kmh=gust, gust_kmh_semantics='instantaneous',
        gust_day_max_kmh=peak_value if same_day else None,
        gust_day_source='provider_reported_daily' if same_day and peak_value is not None else None,
        rain_today=n(r'Pioggia odierna:\s*([\d.,]+)\s*mm', 0, 2000) if same_day else None,
        rain_rate=n(r'Accumulo\s*\(/hr\):\s*([\d.,]+)\s*mm', 0, 2000),
        rain_48h=None,
    )


def fetch_chia():
    request = urllib.request.Request(CHIA_URL, headers={'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive)', 'Accept-Language': 'it-IT,it;q=0.9', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read()
    try:
        page = raw.decode('utf-8')
    except UnicodeDecodeError:
        page = raw.decode('latin-1')
    return parse_chia(page)



SAN_SPERATE_API = 'https://sansperatemeteolive.altervista.org/template/sanSperateDashboardApi.php'
SAN_SPERATE_URL = 'https://sansperatemeteolive.altervista.org/template/pages/station/liveData.php'


def parse_san_sperate(data, now=None):
    """Use native Meteotemplate JSON observations and reported daily extrema."""
    if not isinstance(data, dict) or data.get('status') != 'online':
        raise ValueError('San Sperate station offline or invalid payload')
    now = now or datetime.now(timezone.utc)
    local = datetime.strptime(data['updated'], '%Y-%m-%d %H.%M').replace(tzinfo=ZoneInfo('Europe/Rome'))
    observed = local.astimezone(timezone.utc)
    if observed > now + timedelta(minutes=5) or now - observed > timedelta(minutes=90):
        raise ValueError('San Sperate observation outside freshness window')

    def n(key, lo, hi):
        value = number_value(data.get(key))
        return value if value is not None and lo <= value <= hi else None

    temp = n('T', -60, 65)
    if temp is None:
        raise ValueError('San Sperate outdoor temperature unavailable')
    today = local.date() == now.astimezone(ZoneInfo('Europe/Rome')).date()
    tmin = n('minT', -60, temp + 0.2) if today else None
    tmax = n('maxT', temp - 0.2, 65) if today else None
    daily_gust = n('maxG', 0, 360) if today else None
    return dict(
        station_id='san-sperate-meteolive', name='San Sperate – MeteoLive',
        lat=39.3607, lon=9.0016, elev=41,
        location_precision='approximate',
        location_source='User-reported Via Parrocchia / Via XI Febbraio; nearby parish map reference',
        source_url=SAN_SPERATE_URL, last=observed.isoformat(),
        observation_type='San Sperate MeteoLive · Meteotemplate JSON · posizione indicativa presso la parrocchia',
        temp=temp, tmin=tmin, tmax=tmax, rh=n('H', 0, 100),
        dewpoint=n('D', -80, 65), pressure_hpa=n('P', 850, 1100),
        wind_kmh=n('W', 0, 250), wind_dir=n('B', 0, 360),
        gust_kmh=n('G', 0, 360), gust_kmh_semantics='instantaneous',
        gust_day_max_kmh=daily_gust,
        gust_day_source='provider_reported_daily' if daily_gust is not None else None,
        rain_today=n('totalR', 0, 2000) if today else None,
        rain_rate=n('RR', 0, 2000), rain_48h=None,
    )


def fetch_san_sperate():
    request = urllib.request.Request(SAN_SPERATE_API, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive)',
        'Accept': 'application/json', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=40) as response:
        data = json.load(response)
    return parse_san_sperate(data)



SINNAI_URL = 'https://oroseimeteo.it/stazioni/sinnai/wltab6b.php'
SINNAI_HOME = 'https://www.meteosinnai.altervista.org/'


def parse_sinnai(page, now=None):
    """Parse the station's linked Davis table; reject stale or offline values."""
    parser = PageText()
    parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split())
    if not re.search(r'Stato Centralina:\s*ONLINE\b', text, re.I):
        raise ValueError('MeteoSinnai station status unavailable or offline')
    row = parse_desulo(page, dict(
        station_id='sinnai-meteosinnai', name='Sinnai – MeteoSinnai',
        lat=39.3011871, lon=9.2052834, elev=133,
        location_precision='provider_reported',
        location_source='https://www.lineameteo.it/stazioni.php?id=1352',
        source_url=SINNAI_HOME,
        observation_type='MeteoSinnai · Davis Vantage Pro2 · OroseiMeteo station table'))
    now = now or datetime.now(timezone.utc)
    observed = parse_datetime(row['last'])
    if observed is None or observed > now + timedelta(minutes=5) or now - observed > timedelta(minutes=90):
        raise ValueError('MeteoSinnai observation outside freshness window')
    def n(label, unit, lo, hi):
        found = re.search(label + r'\s*([+-]?\d[\d.,]*)\s*' + unit, text, re.I)
        value = number_value(found[1]) if found else None
        return value if value is not None and lo <= value <= hi else None
    today = observed.astimezone(ZoneInfo('Europe/Rome')).date() == now.astimezone(ZoneInfo('Europe/Rome')).date()
    peak = n('Raffica giornaliera:', 'Km/h', 0, 360) if today else None
    row.update(dewpoint=n('Dew Point:', '°C', -80, 65),
               gust_kmh=n('Raffica:', 'Km/h', 0, 360),
               gust_kmh_semantics='instantaneous',
               gust_day_max_kmh=peak,
               gust_day_source='provider_reported_daily' if peak is not None else None)
    if not today:
        row.update(tmin=None, tmax=None, rain_today=None)
    return row


def fetch_sinnai():
    request = urllib.request.Request(SINNAI_URL, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive)',
        'Accept-Language': 'it-IT,it;q=0.9', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read()
    try:
        page = raw.decode('utf-8')
    except UnicodeDecodeError:
        page = raw.decode('latin-1')
    return parse_sinnai(page)



SANTANTIOCO_CENTRO_URL = 'http://www.santantiocometeo2.altervista.org/meteo/'


def parse_santantioco_centro(page, now=None):
    """Meteobridge public dashboard: preserve source time and native daily values."""
    parser = PageText()
    parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split()).replace('Â°', '°')
    if not re.search(r'Stazione meteo amatoriale di:\s*Sant[’\' ]?Antioco', text, re.I):
        raise ValueError('Sant Antioco station identity unavailable')
    stamp = re.search(r'Dati ricevuti\s*:\s*@?\s*(\d{2}/\d{2}/\d{4})\s*(\d{1,2}:\d{2})', text, re.I)
    if not stamp:
        raise ValueError('Sant Antioco observation time unavailable')
    local = datetime.strptime(stamp[1] + ' ' + stamp[2], '%d/%m/%Y %H:%M').replace(tzinfo=ZoneInfo('Europe/Rome'))
    observed = local.astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    if observed > now + timedelta(minutes=5) or now - observed > timedelta(minutes=90):
        raise ValueError('Sant Antioco observation outside freshness window')
    def n(pattern, lo, hi):
        found = re.search(pattern, text, re.I)
        value = number_value(found[1]) if found else None
        return value if value is not None and lo <= value <= hi else None
    temp = n(r'Temperatura:\s*([+-]?[\d.,]+)\s*°C', -60, 65)
    if temp is None:
        raise ValueError('Sant Antioco outdoor temperature unavailable')
    today = local.date() == now.astimezone(ZoneInfo('Europe/Rome')).date()
    extrema = re.search(r'Oggi\s+Ieri\s+Max:\s*([+-]?[\d.,]+)\s*°C.*?Min:\s*([+-]?[\d.,]+)\s*°C', text, re.I)
    tmax = number_value(extrema[1]) if today and extrema else None
    tmin = number_value(extrema[2]) if today and extrema else None
    if tmin is not None and not -60 <= tmin <= temp + 0.2:
        tmin = None
    if tmax is not None and not temp - 0.2 <= tmax <= 65:
        tmax = None
    wind = re.search(r'Vento:\s*([NSEWO]{1,3})\s*([\d.,]+)\s*km/h', text, re.I)
    speed = number_value(wind[2]) if wind else None
    peak = n(r'Oggi:\s*([\d.,]+)\s*km/h\s*\d{1,2}:\d{2}\s+(?:Gust Month|Raffica mese):', 0, 360) if today else None
    return dict(
        station_id='santantioco-meteo2', name='Sant’Antioco – Via Torino',
        lat=39.06010, lon=8.45047, elev=None,
        location_precision='approximate',
        location_source='User-provided map near Via Torino/Via Venezia; indicative Via Venezia street reference',
        source_url=SANTANTIOCO_CENTRO_URL, last=observed.isoformat(),
        observation_type='SantAntiocoMeteo2 · Meteobridge · posizione indicativa Via Torino/Via Venezia · sorgente HTTP',
        temp=temp, tmin=tmin, tmax=tmax,
        rh=n(r'Umidit(?:à|a):\s*([\d.,]+)\s*%', 0, 100),
        dewpoint=n(r'P\.to Rugiada:\s*([+-]?[\d.,]+)\s*°C', -80, 65),
        pressure_hpa=n(r'Barometro:\s*([\d.,]+)\s*hPa', 850, 1100),
        wind_kmh=speed if speed is not None and 0 <= speed <= 250 else None,
        wind_dir=compass_degrees(wind[1]) if wind else None,
        gust_kmh=n(r'Raffica:\s*([\d.,]+)\s*km/h', 0, 360),
        gust_kmh_semantics='instantaneous',
        gust_day_max_kmh=peak,
        gust_day_source='provider_reported_daily' if peak is not None else None,
        rain_today=n(r'Pioggia odierna:\s*([\d.,]+)\s*mm', 0, 2000) if today else None,
        rain_rate=n(r'Accumulo\s*\(/hr\):\s*([\d.,]+)\s*mm', 0, 2000),
        rain_48h=None,
    )


def fetch_santantioco_centro():
    request = urllib.request.Request(SANTANTIOCO_CENTRO_URL, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive)',
        'Accept-Language': 'it-IT,it;q=0.9', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=40) as response:
        raw = response.read()
    try:
        page = raw.decode('utf-8')
    except UnicodeDecodeError:
        page = raw.decode('latin-1')
    return parse_santantioco_centro(page)


METEOCLOUD_STATIONS = {
    810: ('guspini-meteocloud-810', 'Guspini', 'Via Aldo Moro', 'IGUSPI1', 39.546, 8.648, 94),
    630: ('carbonia-meteocloud-630', 'Carbonia', 'Via Sapri', 'ICARBO18', 39.155, 8.516, 72),
    803: ('carbonia-meteocloud-803', 'Carbonia', 'Via San Gennaro', 'ICARBO51', 39.180, 8.512, 115),
    802: ('carbonia-meteocloud-802', 'Carbonia', 'Via Caprera', 'ISARDEGN71', 39.174, 8.510, 83),
    809: ("musei-meteocloud-809", "Musei", "Via Lamarmora", "IMUSEI1", 39.301, 8.667, 118),
    807: ("iglesias-meteocloud-807", "Iglesias", "Via Fratelli Cairoli", "IIGLES31", 39.309, 8.531, 199),
    806: ("iglesias-meteocloud-806", "Iglesias", "Via Efisio Tola", "IIGLES29", 39.31, 8.559, 162),
    804: ("perdaxius-meteocloud-804", "Perdaxius", "Is Porcus", "IPERDA7", 39.173, 8.614, 136),
    652: ("santanna-arresi-meteocloud-652", "Sant'Anna Arresi", "Is Potettus", "ISANTA1581", 38.996, 8.592, 35),
    801: ("santadi-meteocloud-801", "Santadi", "Via Murdeu", "ISANTA2453", 39.096, 8.717, 113),
    800: ("santadi-meteocloud-800", "Santadi", "Via Terresoli", "ISANTA1009", 39.091, 8.742, 142),
    805: ("villamassargia-meteocloud-805", "Villamassargia", "Via Sant'Antioco", "IVILLA1862", 39.274, 8.638, 130),
    665: ("sanluri-meteocloud-665", "Sanluri", "Via Carlo Felice", "ISANLU125", 39.564, 8.894, 142),
    287: ("carbonia-meteocloud-287", "Carbonia", "Loc. Medau desogus", "ICARBO79", 39.2, 8.482, 76),
    381: ("san-giovanni-suergiu-meteocloud-381", "San Giovanni Suergiu", "Is Langonis", "ISANGI166", 39.12, 8.52, 21),
    383: ("santantioco-meteocloud-383", "Sant'Antioco", "Via Silesu", "ISANTA1262", 39.065, 8.454, 24),
    473: ("assemini-meteocloud-473", "Assemini", "Via Caravaggio", "IASSEM10", 39.3, 8.992, 6),
    627: ("cagliari-genneruxi-meteocloud-627", "Cagliari", "Piazza Svizzera", "ICAGLI51", 39.224, 9.134, 14),
    651: ("guasila-meteocloud-651", "Cagliari", "Via Eugenio Montale", "IGUASI1", 39.557, 9.042, 212),
    634: ("capoterra-frutti-doro-meteocloud-634", "Capoterra", "Via dei Giacinti", "ISARDEGN67", 39.144, 9.014, 5),
    820: ("goni-meteocloud-820", "Maracalagonis", "Strada Provinciale 23", "IGONI2", 39.565, 9.266, 550),
    657: ("dorgali-concaedonnu-meteocloud-657", "Dorgali", "Strada Statale 125 Orientale Sarda", "IDORGA3", 40.282, 9.591, 139),
    821: ("nuoro-noddule-meteocloud-821", "Nuoro", "Strada Statale 389 di Buddusò e del Correboi", "INUORO10", 40.387, 9.283, 747),
    648: ("ovodda-murunzone-meteocloud-648", "Ovodda", "Via Grazia Deledda", "IOVODD2", 40.095, 9.162, 720),
    654: ("tertenia-sa-focixedda-meteocloud-654", "Tertenia", "Sa Focixedda", "ITERTE12", 39.693, 9.644, 19),
    656: ("triei-meteocloud-656", "Triei", "Via Roma", "ITRIEI2", 40.036, 9.64, 127),
    818: ("abbasanta-meteocloud-818", "Abbasanta", "Via Salvatore Mannironi", "IABBAS1", 40.129, 8.823, 319),
    817: ("boroneddu-meteocloud-817", "Boroneddu", "Via Maggiore Pietro Toselli", "IBORON13", 40.112, 8.87, 216),
    647: ("busachi-perda-ispanu-meteocloud-647", "Busachi", "Strada Provinciale 71 Perda Ispanu", "IBUSACHI2", 40.035, 8.908, 484),
    638: ("laconi-santa-sofia-meteocloud-638", "Laconi", "Via della Borgata Santa Sofia", "ISARDEGN75", 39.862, 9.121, 773),
    819: ("nughedu-santa-vittoria-meteocloud-819", "Nughedu Santa Vittoria", "Via Ugo Foscolo", "INUGHE3", 40.102, 8.955, 516),
    646: ("oristano-agro-meteocloud-646", "Oristano", "Strada provinciale 60", "IORIST10", 39.952, 8.576, 6),
    816: ("paulilatino-meteocloud-816", "Paulilatino", "Via Nazionale", "IPAULI12", 40.086, 8.765, 290),
    815: ("santa-giusta-meteocloud-815", "Santa Giusta", "Via Enrico Fermi", "ISANTA1334", 39.879, 8.613, 7),
    811: ("terralba-pauli-camedda-meteocloud-811", "Terralba", "Strada 3 Est", "ITERRA299", 39.711, 8.615, 7),
    814: ("villaurbana-meteocloud-814", "Villaurbana", "Via Roma", "IVILLA1937", 39.886, 8.778, 92),
    631: ("alghero-viale-europa-meteocloud-631", "Alghero", "Viale Europa", "IALGHE35", 40.578, 8.315, 5),
    641: ("arzachena-mascaratu-meteocloud-641", "Arzachena", "Via Rena", "IARZAC12", 41.141, 9.4, 152),
    822: ("benetutti-meteocloud-822", "Benetutti", "Via Eleonora d'Arborea", "IBENET13", 40.459, 9.163, 378),
    662: ("calangianus-tondini-meteocloud-662", "Calangianus", "Strada Provinciale 136", "ICALAN1", 40.975, 9.241, 216),
    660: ("olbia-punta-protea-meteocloud-660", "Olbia", "Strada della Certosa", "IOLBIA36", 41.024, 9.56, 8),
    629: ("olbia-via-virgilio-meteocloud-629", "Olbia", "Via Virgilio", "IOLBIA42", 40.916, 9.498, 3),
    644: ("olmedo-meteocloud-644", "Olmedo", "Via Joice Lussu", "IOLMED7", 40.651, 8.375, 53),
    826: ("osilo-san-valentino-meteocloud-826", "Osilo", "Via San Valentino", "IOSILO1", 40.741, 8.674, 586),
    823: ("ozieri-manneddu-meteocloud-823", "Ozieri", "Vicolo A di Via San Michele", "IOZIER7", 40.581, 9.002, 419),
    825: ("ploaghe-bilione-meteocloud-825", "Ploaghe", "Strada Provinciale 76 Ploaghe - Fenosu", "IPLOAG1", 40.702, 8.723, 523),
    632: ("porto-torres-meteocloud-632", "Porto Torres", "Via Ludovico Ariosto", "IPORTO448", 40.836, 8.408, 22),
    661: ("santantonio-di-gallura-meteocloud-661", "Sant'Antonio di Gallura", "Via santu jacu", "ISANTA1180", 41.001, 9.392, 299),
    642: ("santa-teresa-gallura-meteocloud-642", "Santa Teresa Gallura", "Via James Cook", "ISANTA2106", 41.225, 9.217, 82),
    643: ("badesi-meteocloud-643", "Valledoria", "Via Guglielmo Marconi", "IBADESI2", 40.967, 8.881, 116),
    645: ("villanova-monteleone-meteocloud-645", "Villanova Monteleone", "Strada Vicinale Sa Serra Rios de Campu Bena 'e Creja", "IVILLA1646", 40.512, 8.47, 542),
}

# Display names from the linked Weather Underground station metadata. Keep
# MeteoCloud's literal labels above solely for validating the source identity.
METEOCLOUD_DISPLAY_NAMES = {
    627: 'Cagliari – Genneruxi',
    651: 'Guasila',
    634: 'Capoterra – Frutti d’Oro',
    820: 'Goni – Pranu Muttedu',
    657: 'Dorgali – Concaedonnu',
    821: 'Nuoro – Noddule',
    648: 'Ovodda – Murunzone',
    647: 'Busachi – Perda Ispanu',
    638: 'Laconi – Santa Sofia',
    646: 'Oristano – Agro',
    811: 'Terralba – Pauli Camedda',
    641: 'Arzachena – Mascaratu',
    822: 'Benetutti',
    662: 'Calangianus – Tondini',
    660: 'Olbia – Punta Protea',
    644: 'Olmedo',
    826: 'Osilo – San Valentino',
    823: 'Ozieri – Manneddu',
    825: 'Ploaghe – Bilione',
    661: 'Sant’Antonio di Gallura – San Giacomo',
    642: 'Santa Teresa Gallura – Via James Cook',
    643: 'Badesi – Settore ovest',
    645: 'Villanova Monteleone – Sa Serra',
}


def meteocloud_url(key):
    return f'https://www.meteocloud.it/rete/popup/popupdati.php?a={key}&tc=c&lang=it'


METEOCLOUD_GUSPINI_URL = meteocloud_url(810)


def parse_meteocloud(page, key, now=None):
    station_id, city, street, pws, lat, lon, elev = METEOCLOUD_STATIONS[key]
    parser = PageText()
    parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split())
    if not re.search(re.escape(city) + r'\s*[—–-]\s*' + re.escape(street) + r'\b', text, re.I) or not re.search(r'\b' + re.escape(pws) + r'\b', text):
        raise ValueError('MeteoCloud station identity changed')
    if not re.search(r'\bONLINE\b', text) or re.search(r'\bOFFLINE\b', text):
        raise ValueError('MeteoCloud station offline')
    stamp = re.search(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*\(UTC([+-]\d{1,2})(?::(\d{2}))?\)', text)
    if not stamp:
        raise ValueError('MeteoCloud observation timestamp missing')
    offset = int(stamp[2]) * 60 + (int(stamp[3] or 0) * (-1 if stamp[2].startswith('-') else 1))
    observed = datetime.strptime(stamp[1], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone(timedelta(minutes=offset))).astimezone(timezone.utc)
    now = now or datetime.now(timezone.utc)
    if observed > now + timedelta(minutes=5) or now - observed > timedelta(minutes=90):
        raise ValueError('MeteoCloud observation outside freshness window')
    today = observed.astimezone(ZoneInfo('Europe/Rome')).date() == now.astimezone(ZoneInfo('Europe/Rome')).date()
    def n(pattern, lo, hi):
        match = re.search(pattern, text, re.I)
        value = number_value(match[1]) if match else None
        return value if value is not None and lo <= value <= hi else None
    temp = n(r'Temperatura\s+([+-]?[\d.,]+)\s*°C', -60, 65)
    rh = n(r'Umidità\s+([\d.,]+)\s*%', 0, 100)
    if temp is None or rh == 0:
        raise ValueError('MeteoCloud outdoor sensor unavailable or invalid')
    extrema = re.search(r'Temperatura\s+[+-]?[\d.,]+\s*°C\s*▼\s*([+-]?[\d.,]+)\s*°C\s+\d{2}:\d{2}:\d{2}\s*▲\s*([+-]?[\d.,]+)\s*°C', text)
    tmin = number_value(extrema[1]) if today and extrema else None
    tmax = number_value(extrema[2]) if today and extrema else None
    if tmin is not None and not -60 <= tmin <= temp + 0.2:
        tmin = None
    if tmax is not None and not temp - 0.2 <= tmax <= 65:
        tmax = None
    direction = re.search(r'Dir\.Attuale:\s*([NSEWO]{1,3})\b', text, re.I)
    peak = n(r'Max Raff\.:\s*([\d.,]+)\s*km/h', 0, 360) if today else None
    return dict(
        station_id=station_id, name=METEOCLOUD_DISPLAY_NAMES.get(key, f'{city} – {street}'),
        lat=lat, lon=lon, elev=elev,
        location_precision='provider_reported', location_source=f'https://www.wunderground.com/dashboard/pws/{pws}',
        source_url=meteocloud_url(key), last=observed.isoformat(),
        observation_type=f'MeteoCloud {key} · Weather Underground {pws}',
        temp=temp, tmin=tmin, tmax=tmax, rh=rh,
        dewpoint=n(r'DEW POINT\s+([+-]?[\d.,]+)\s*°C', -80, 65),
        pressure_hpa=n(r'Pressione\s+([\d.,]+)\s*hPa', 850, 1100),
        wind_kmh=n(r'Vento\s+([\d.,]+)\s*km/h', 0, 250),
        wind_dir=compass_degrees(direction[1]) if direction else None,
        gust_kmh=n(r'(?<!Max )Raff\.:\s*([\d.,]+)\s*km/h', 0, 360),
        gust_kmh_semantics='instantaneous',
        gust_day_max_kmh=peak, gust_day_source='provider_reported_daily' if peak is not None else None,
        rain_today=n(r'Pioggia Giorn\.\s*([\d.,]+)\s*mm', 0, 2000) if today else None,
        rain_rate=n(r'Rain Rate:\s*([\d.,]+)\s*mm/h', 0, 2000),
        rain_48h=None,
    )


def fetch_meteocloud(key):
    request = urllib.request.Request(meteocloud_url(key), headers={
        'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive)',
        'Accept-Language': 'it-IT,it;q=0.9', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(request, timeout=30) as response:
        page = response.read().decode(response.headers.get_content_charset() or 'utf-8', 'replace')
    return parse_meteocloud(page, key)


def parse_meteocloud_guspini(page, now=None):
    return parse_meteocloud(page, 810, now)


def fetch_meteocloud_guspini():
    return fetch_meteocloud(810)


def dms_coordinate(text):
    nums = re.findall(r'\d+(?:\.\d+)?', str(text))
    if len(nums) != 3:
        raise ValueError('Station coordinate unavailable')
    d, m, sec = map(float, nums)
    if m >= 60 or sec >= 60:
        raise ValueError('Invalid station coordinate')
    return (d + m/60 + sec/3600) * (-1 if re.search(r'[SW]', str(text)) else 1)


def parse_serramanna(p):
    if 'Serramanna' not in str(p.get('location')):
        raise ValueError('Serramanna station identity changed')
    observed = datetime.strptime(p['update'], '%d/%m/%Y %H:%M:%S').replace(tzinfo=ZoneInfo('Europe/Rome'))
    def field(key, kind, unit):
        return metric_value(dict(convertedValue=p.get(key), unitLabel=p.get(unit)), kind)
    temp = field('temp', 'temperature', 'tempunit')
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Serramanna outdoor temperature unavailable')
    daily = str(p.get('rollovertime')).lower() == 'midnight'
    elevation = re.fullmatch(r'([\d.,]+)\s*m', str(p.get('altitude')))
    return dict(station_id='serramannameteo', name='Serramanna – Campu Sa Lua',
        lat=dms_coordinate(p['latitude']), lon=dms_coordinate(p['longitude']),
        elev=number_value(elevation[1]) if elevation else None,
        source_url=SERRAMANNA_URL, last=observed.astimezone(timezone.utc).isoformat(),
        observation_type='SerramannaMeteo · ' + str(p.get('stationtype') or 'Cumulus MX'),
        temp=temp, tmin=field('tempTL','temperature','tempunit') if daily else None,
        tmax=field('tempTH','temperature','tempunit') if daily else None,
        rh=number_value(p.get('hum')), pressure_hpa=field('press','pressure','pressunit'),
        wind_kmh=field('wspeed','wind','windunit'), wind_dir=number_value(p.get('avgbearing')),
        gust_kmh=field('wgustTM','wind','windunit') if daily else None,
        rain_today=field('rmidnight','rain','rainunit'), rain_rate=metric_value(dict(convertedValue=p.get('rrate'),unitLabel=str(p.get('rainunit'))+'/h'),'rain_rate'),
        rain_48h=None)


def fetch_serramanna():
    return parse_serramanna(public_json('https://www.serramannameteo.it/websitedata.json'))


def parse_meana(p):
    if str(p.get('station',{}).get('city','')).casefold() != 'meanasardo':
        raise ValueError('Meana Sardo station identity changed')
    observed = weatherlink_time(p.get('time',{}).get('unixtime'))
    units = p['station'].get('units','').split(',')
    if len(units) < 4:
        raise ValueError('Meana Sardo units unavailable')
    def field(group, key, kind, unit):
        return metric_value(dict(convertedValue=p.get(group,{}).get(key),unitLabel=unit),kind)
    temp = field('temperature','current','temperature',units[0])
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Meana Sardo outdoor temperature unavailable')
    wind_unit = 'km/h' if units[2] == 'kmh' else units[2]
    rain_rate = field('rain','currrate','rain_rate',units[3]+'/h')
    # The operator's own renderer reports no rain when current rain is zero,
    # otherwise leaves intensity unavailable if the rate field is missing.
    if rain_rate is None and number_value(p.get('rain',{}).get('current')) == 0:
        rain_rate = 0
    return dict(station_id='meanasardometeo-peldu-murone',name='Meana Sardo – Peldu Murone',
        lat=39.95,lon=9.0666666667,elev=588,location_precision='arcminute',
        source_url=MEANA_URL,last=observed.isoformat(),
        observation_type='MeanaSardoMeteo · Davis Vantage Vue · coordinate arrotondate del gestore',
        temp=temp,tmin=field('temperature','min','temperature',units[0]),tmax=field('temperature','max','temperature',units[0]),
        rh=number_value(p.get('humidity',{}).get('current')),
        pressure_hpa=field('barometer','current','pressure',units[1]),
        wind_kmh=field('wind','current','wind',wind_unit),wind_dir=compass_degrees(p.get('wind',{}).get('currdir')),
        gust_kmh=field('wind','todaygust','wind',wind_unit),rain_today=field('rain','today','rain',units[3]),
        rain_rate=rain_rate,rain_48h=None)


def parse_meana_live(payload):
    station = payload['stazioni']['meana']
    if (station.get('nome') != 'Meana Sardo' or station.get('quota_m') != 588 or
            station.get('stato') != 'online' or station.get('cache_vecchia')):
        raise ValueError('Meana unavailable or stale')
    observed = datetime.strptime(station['aggiornato'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('Europe/Rome'))
    a = station['attuali']
    extremes = station.get('estremi') or {}
    temp = number_value(a.get('temp'))
    if temp is None or not -40 <= temp <= 55:
        raise ValueError('Invalid Meana temperature')
    return dict(station_id='meanasardometeo-peldu-murone', name='Meana Sardo – Peldu Murone',
        lat=39.945278, lon=9.068611, elev=588, location_precision='provider_reported',
        source_url=MEANA_URL, last=observed.astimezone(timezone.utc).isoformat(),
        observation_type='MeanaSardoMeteo · Davis Vantage Vue',
        temp=temp, tmin=number_value(extremes.get('temp_min')), tmax=number_value(extremes.get('temp_max')),
        rh=number_value(a.get('umid')), pressure_hpa=number_value(a.get('pressione')),
        wind_kmh=number_value(a.get('vento')), wind_dir=number_value(a.get('dir_gradi')),
        gust_kmh=number_value(extremes.get('raffica_giorno')),
        rain_today=number_value((station.get('pioggia') or {}).get('giorno')),
        rain_rate=number_value(a.get('rain_rate')), rain_48h=None)


def fetch_meana():
    return parse_meana_live(public_json('https://mappa.oroseimeteo.it/meana/stazioni_json.php'))


def fetch_nolza():
    row = parse_desulo(public_html(NOLZA_URL),dict(station_id='meanasardometeo-nolza',name='Meana Sardo – Nolza',
        lat=39.916944,lon=9.074722,elev=720,source_url=NOLZA_URL,observation_type='MeanaSardoMeteo / OroseiMeteo · Nolza'))
    try:
        wind = public_json('https://www.oroseimeteo.it/stazioni/nolza/vento.php')
        if not wind.get('error'):
            row['wind_kmh'] = number_value(wind.get('wind_speed'))
            row['wind_dir'] = compass_degrees(wind.get('wind_direction'))
    except (OSError, ValueError, TypeError):
        pass
    return row


def fetch_santelias():
    return parse_desulo(public_html(SANTELIAS_URL),dict(station_id='meanasardometeo-santelias',name='Meana Sardo – Sant’Elias',
        lat=39.930275,lon=9.121454,elev=1080,source_url=SANTELIAS_URL,observation_type='MeanaSardoMeteo / OroseiMeteo · Sant’Elias'))


def parse_meteoman(raw):
    values = raw.strip().split('|')
    if len(values) < 33:
        raise ValueError('Meteoman public data incomplete')
    observed = datetime.strptime(values[0]+' '+values[1], '%d/%m/%y %H:%M').replace(tzinfo=ZoneInfo('Europe/Rome'))
    def metric(i, kind, unit):
        return metric_value(dict(convertedValue=values[i],unitLabel=values[unit]),kind)
    temp = metric(2,'temperature',14)
    if temp is None or not -60 <= temp <= 65:
        raise ValueError('Meteoman outdoor temperature unavailable')
    # Coordinates are rounded to minutes in the operator's station sheet.
    return dict(station_id='villacidro-meteoman', name='Villacidro',
        lat=39.5,lon=8.7,elev=265,location_precision='arcminute',
        source_url='https://meteoman.altervista.org/wxindex_new.php',last=observed.astimezone(timezone.utc).isoformat(),
        observation_type='Meteoman · Davis Vantage Vue · coordinate arrotondate del gestore',
        temp=temp,tmin=metric(28,'temperature',14),tmax=metric(26,'temperature',14),
        rh=number_value(values[3]),pressure_hpa=metric(10,'pressure',15),
        wind_kmh=metric(5,'wind',13),wind_dir=number_value(values[7]),gust_kmh=metric(32,'wind',13),
        rain_today=metric(9,'rain',16),rain_rate=metric_value(dict(convertedValue=values[8],unitLabel=values[16]+'/h'),'rain_rate'),rain_48h=None)


def fetch_meteoman():
    return parse_meteoman(public_html('https://meteoman.altervista.org/WLrealtime.txt'))


def parse_decimomannu(page):
    # This provider publishes a three-decimal map location but no reliable elevation.
    return parse_desulo(page,dict(station_id='decimomannu-meteoproject',name='Decimomannu – Osservatorio comunale',
        lat=39.312,lon=8.961,elev=None,location_precision='0.001 degree',
        source_url='https://stazioni.meteoproject.it/dati/decimomannu/tabella-vuota.php',
        observation_type='MeteoProject · osservatorio comunale di Decimomannu'))


def fetch_decimomannu():
    return parse_decimomannu(public_html('https://stazioni.meteoproject.it/dati/decimomannu/tabella-vuota.php'))


def parse_vedetta_station(page, station_id, name, lat, lon, source_url, observation_type):
    parser = PageText(); parser.feed(page)
    text = ' '.join(' '.join(parser.parts).split())
    stamp = re.search(r'(\d{2}:\d{2}:\d{2})\s+(\d{2}/\d{2}/\d{4})',text)
    if not stamp: raise ValueError(f'{name} observation time unavailable')
    observed = datetime.strptime(stamp[2]+' '+stamp[1],'%d/%m/%Y %H:%M:%S').replace(tzinfo=ZoneInfo('Europe/Rome'))
    def n(label,unit):
        m=re.search(label+r'\s*([+-]?[\d.,]+)\s*'+unit,text,re.I)
        return number_value(m[1]) if m else None
    def wind(label):
        value=n(label,'kts')
        return round(value*1.852,3) if value is not None else None
    temp=n('Temperatura:','°C')
    speed=wind('Vento Attuale:')
    if temp is None and speed is None: raise ValueError(f'{name} observations unavailable')
    direction=re.search(r'Direzione:\s*([NSEWO]{1,3})\b',text,re.I)
    return dict(station_id=station_id,name=name,
        lat=lat,lon=lon,elev=None,
        source_url=source_url,
        last=observed.astimezone(timezone.utc).isoformat(),observation_type=observation_type,
        temp=temp,tmin=None,tmax=None,rh=n('Umidità:','%'),pressure_hpa=n('Pressione:','hpa'),
        wind_kmh=speed,wind_dir=compass_degrees(direction[1]) if direction else None,
        gust_kmh=wind('Raffica MAX OGGI:'),rain_today=None,rain_rate=None,rain_48h=None)


def parse_panoramicams(payload, station):
    records = payload if isinstance(payload, list) else [payload]
    valid = []
    for record in records:
        if not isinstance(record, dict) or not record.get('dateutc'):
            continue
        try:
            observed = datetime.strptime(record['dateutc'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        valid.append((observed, record))
    if not valid:
        raise ValueError('Panoramicams Ecowitt observation unavailable')
    observed, record = max(valid, key=lambda item: item[0])

    temp_c = number_value(record.get('tempc'))
    temp_f = number_value(record.get('tempf'))
    temp_from_f = (temp_f - 32) * 5 / 9 if temp_f is not None and -80 <= temp_f <= 140 else None
    # Some feeds return a mismatched Celsius field while Fahrenheit remains valid.
    if temp_c == -17.78 and temp_f is None:
        temp = None  # Ecowitt missing-temperature sentinel; tempinf is indoor.
    elif temp_c is None or not -60 <= temp_c <= 65 or (temp_from_f is not None and abs(temp_c - temp_from_f) > 2):
        temp = temp_from_f
    else:
        temp = temp_c
    if temp is not None and not -60 <= temp <= 65:
        temp = None

    def bounded(key, low, high):
        value = number_value(record.get(key))
        return value if value is not None and low <= value <= high else None

    observed_local = observed.astimezone(ZoneInfo('Europe/Rome'))
    today_local = datetime.now(timezone.utc).astimezone(ZoneInfo('Europe/Rome')).date()
    daily_valid = observed_local.date() == today_local
    pressure_in = bounded('baromrelin', 20, 35)
    wind = bounded('windspeedkmh', 0, 250)
    if wind is None:
        mph = bounded('windspeedmph', 0, 160)
        wind = round(mph * 1.609344, 3) if mph is not None else None
    wind_direction = bounded('winddir_avg10m', 0, 360)
    if wind_direction is None:
        wind_direction = bounded('winddir', 0, 360)
    # windgustkmh è la raffica dell'osservazione corrente; non è il massimo
    # giornaliero. Se maxdailygust manca, il massimo giornaliero resta assente.
    gust = bounded('maxdailygust', 0, 300) if daily_valid else None
    rain_day_in = bounded('dailyrainin', 0, 20) if daily_valid else None
    rain_rate_in = bounded('rainratein', 0, 10)
    rh = bounded('humidity', 0, 100)
    if all(value is None for value in (temp, wind, rh, rain_rate_in)):
        raise ValueError('Panoramicams Ecowitt has no usable current observations')

    return dict(
        station_id=station['station_id'], name=station['name'],
        lat=station['lat'], lon=station['lon'], elev=None,
        source_url=station['source_url'], last=observed.isoformat(),
        observation_type='Panoramicams · Ecowitt · coordinate indicativa dell’area',
        temp=round(temp, 2) if temp is not None else None, tmin=None, tmax=None,
        rh=rh, pressure_hpa=round(pressure_in * 33.8638866667, 1) if pressure_in is not None else None,
        wind_kmh=wind, wind_dir=wind_direction, gust_kmh=gust,
        gust_day_max_kmh=gust, gust_day_source='ecowitt_provider_daily' if gust is not None else None,
        rain_today=round(rain_day_in * 25.4, 2) if rain_day_in is not None else None,
        rain_rate=round(rain_rate_in * 25.4, 2) if rain_rate_in is not None else None,
        rain_48h=None,
    )


def fetch_panoramicams(station):
    url = 'https://panoramicams.com/ecowitt/get_json.php?' + urllib.parse.urlencode({
        'station': 'panoramicamsweather_' + station['feed'], 'location': station['area']})
    # The public feed rejects bare urllib requests; send the same page context
    # and JSON Accept header used by the Panoramicams embedded widget.
    request = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive/1.0)',
        'Referer': 'https://panoramicams.com/',
        'Accept': 'application/json',
    })
    # Keep the provider's endpoint from receiving a burst of many simultaneous
    # requests when all webcam stations are refreshed in the same run.
    with PANORAMICAMS_REQUESTS:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.load(response)
    return parse_panoramicams(payload, station)


def parse_caletta(page):
    return parse_vedetta_station(page,'siniscola-la-caletta','Siniscola – La Caletta',40.602227,9.750968,
        'https://vedetta.org/webcam/italia/sardegna/nuoro/siniscola-la-caletta/',
        'Vedetta · El Barrio del Mar · dati numerici pubblici')


def fetch_caletta():
    return parse_caletta(public_html('https://vedetta.org/image-client/siniscola-la-caletta/meteo/dati_meteo.html'))


def fetch_punta_negra():
    return parse_vedetta_station(public_html('https://vedetta.org/image-client/alghero-punta-negra/meteo/dati_meteo.html'),
        'alghero-punta-negra','Alghero – Punta Negra',40.593717,8.272801,
        'https://vedetta.org/webcam/italia/sardegna/sassari/alghero-punta-negra/',
        'Vedetta · Punta Negra · dati numerici pubblici')


def fetch_sant_antioco():
    return parse_vedetta_station(public_html('https://vedetta.org/image-client/sant-antioco/meteo/dati_meteo.html'),
        'sant-antioco','Sant’Antioco',39.098063,8.420910,
        'https://vedetta.org/webcam/italia/sardegna/carbonia-iglesias/sant-antioco/',
        'Vedetta · Isola di Sant’Antioco · dati numerici pubblici')


def fetch_isola_rossa():
    return parse_vedetta_station(public_html('https://vedetta.org/vedetta/isola-rossa/index.php'),
        'isola-rossa','Isola Rossa – La Marinedda',41.014469,8.886764,
        'https://vedetta.org/webcam/italia/sardegna/sassari/isola-rossa/',
        'Vedetta · La Marinedda · dati numerici pubblici')


def add_sampled_temperature_extremes(rows, retained):
    """Keep provider daily extrema monotonic and label sampled fallback data."""
    for row in rows:
        if row.get('acquisition_status') == 'pressure_only':
            continue
        temp = number_value(row.get('temp'))
        observed = parse_datetime(row.get('last'))
        if observed is None:
            continue
        local_day = observed.astimezone(ZoneInfo('Europe/Rome')).date().isoformat()
        old = retained.get(row.get('station_id'), {})
        old_stamp = parse_datetime(old.get('last'))
        old_day = old.get('extrema_day') or (
            old_stamp.astimezone(ZoneInfo('Europe/Rome')).date().isoformat() if old_stamp else None)
        same_day = old_day == local_day
        old_temp = number_value(old.get('temp')) if same_day else None
        old_min = number_value(old.get('tmin')) if same_day else None
        old_max = number_value(old.get('tmax')) if same_day else None
        direct_min = number_value(row.get('tmin'))
        direct_max = number_value(row.get('tmax'))
        rejected_anomalies = []
        for field, value in (('tmin', direct_min), ('tmax', direct_max)):
            if value is None or temp is None:
                continue
            inconsistent = (abs(value - temp) > 30
                            or (field == 'tmin' and value > temp + 0.2)
                            or (field == 'tmax' and value < temp - 0.2))
            if inconsistent:
                if field == 'tmin':
                    direct_min = None
                else:
                    direct_max = None
                rejected_anomalies.append(field)
        if temp is not None and old_min is not None and (abs(old_min - temp) > 30 or old_min > temp + 0.2):
            old_min = None
            rejected_anomalies.append('retained_tmin')
        if temp is not None and old_max is not None and (abs(old_max - temp) > 30 or old_max < temp - 0.2):
            old_max = None
            rejected_anomalies.append('retained_tmax')
        if temp is None and direct_min is None and direct_max is None:
            continue
        is_new_sample = temp is not None and (old_stamp is None or observed > old_stamp)
        gap_minutes = ((observed - old_stamp).total_seconds() / 60
                       if old_stamp is not None and same_day and observed > old_stamp else None)
        samples = (int(old.get('extrema_samples') or (1 if old_temp is not None else 0)) if same_day else 0)
        if is_new_sample:
            samples += 1

        sampled_min = min([v for v in (old_min, temp) if v is not None], default=None)
        sampled_max = max([v for v in (old_max, temp) if v is not None], default=None)
        # Un estremo valido dello stesso giorno non può essere annullato da
        # una risposta parziale successiva, anche se il provider espone dati
        # nativi. Una rettifica va gestita e documentata esplicitamente.
        row['tmin'] = min(v for v in (direct_min, old_min, temp) if v is not None) if any(v is not None for v in (direct_min, old_min, temp)) else None
        row['tmax'] = max(v for v in (direct_max, old_max, temp) if v is not None) if any(v is not None for v in (direct_max, old_max, temp)) else None
        sampled_fields = []
        if direct_min is None and sampled_min is not None:
            sampled_fields.append('min')
        if direct_max is None and sampled_max is not None:
            sampled_fields.append('max')

        reported_fields = []
        if direct_min is not None or old_min is not None: reported_fields.append('min')
        if direct_max is not None or old_max is not None: reported_fields.append('max')
        if row['tmin'] is not None or row['tmax'] is not None:
            row['extrema_source'] = 'provider_reported+network_sampled_10min' if reported_fields and sampled_fields else 'provider_reported_daily' if reported_fields else 'network_sampled_10min'
            row['extrema_samples'] = samples
            row['extrema_day'] = local_day
            row['extrema_coverage'] = ('provider_daily_values' if direct_min is not None and direct_max is not None
                                       else 'sampled_gap_recovered' if gap_minutes is not None and gap_minutes > 30
                                       else 'sampled_partial')
            row['extrema_gap_minutes'] = round(gap_minutes, 1) if gap_minutes is not None else None
            row['tmin_provisional'] = direct_min is None and old_min is None
            row['tmax_provisional'] = direct_max is None and old_max is None
        if rejected_anomalies:
            row['extrema_anomaly_fields'] = sorted(set(rejected_anomalies))


def parse_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return None


def collect(sources, previous):
    """Refresh providers concurrently, retry errors, and isolate outages."""
    retained = {row['station_id']: row for row in previous.get('stations', [])}
    results = {}
    failures = {}

    def fetch_with_retry(fetcher):
        last_error = None
        for attempt in range(3):
            try:
                return fetcher(), None
            except Exception as error:
                last_error = error
                if isinstance(error, urllib.error.HTTPError) and error.code in (401,403,404,410,429):
                    break  # wait for the next scheduled cycle
                if attempt < 2:
                    time.sleep((2, 5)[attempt])
        return None, last_error

    with ThreadPoolExecutor(max_workers=10, thread_name_prefix='station') as pool:
        jobs = {pool.submit(fetch_with_retry, fetcher): station_id
                for station_id, fetcher in sources}
        for future in as_completed(jobs):
            station_id = jobs[future]
            try:
                row, error = future.result()
            except Exception as unexpected:
                row, error = None, unexpected
            if row is not None:
                stamp = parse_datetime(row.get('last'))
                prior = parse_datetime(retained.get(station_id, {}).get('last'))
                limit = datetime.now(timezone.utc) + timedelta(minutes=5)
                if (stamp and stamp > limit) or (prior and prior <= limit and (not stamp or stamp < prior)):
                    print(f'::warning::{station_id}: timestamp futuro, mancante o regressivo')
                    row, error = None, ValueError('invalid observation time')
            if row is not None:
                results[station_id] = row
                continue
            failures[station_id] = type(error).__name__ if error else 'UnexpectedError'
            if isinstance(error, urllib.error.HTTPError):
                print(f'{station_id} HTTP {error.code}')
            if station_id.startswith('panoramicams-') and error is not None:
                print(f'{station_id} source error: {error!r}')
            if station_id == 'desulo-bakumeteo' and isinstance(error, urllib.error.URLError):
                print('Desulo public source connection:', str(error.reason)[:180])
            if station_id in retained:
                row = dict(retained[station_id])
                if station_id == 'desulo-bakumeteo':
                    row.update(name='Desulo',observation_type='Sardegna Clima · Desulo 945 m')
                results[station_id] = row

    fresh = sum(1 for station_id, _ in sources if station_id in results and station_id not in failures)
    if not fresh:
        raise RuntimeError('No local station could be refreshed; previous dataset preserved')
    rows = [results[station_id] for station_id, _ in sources if station_id in results]
    add_sampled_temperature_extremes(rows, retained)
    for row in rows:
        if row.get('station_id') in failures:
            row['acquisition_status'] = 'retained_after_source_failure'
            if row.get('extrema_day') == datetime.now(ZoneInfo('Europe/Rome')).date().isoformat():
                row['extrema_coverage'] = 'incomplete_source_outage'
    # Distinguish provider-reported daily peaks from instantaneous/current gusts.
    # Do not silently turn an instantaneous gust into a daily maximum.
    today = datetime.now(ZoneInfo('Europe/Rome')).date().isoformat()
    for row in rows:
        if row.get('acquisition_status') == 'pressure_only': continue
        observed = parse_datetime(row.get('last'))
        old = retained.get(row.get('station_id'), {})
        old_day = old.get('gust_day') or (
            parse_datetime(old.get('last')).astimezone(ZoneInfo('Europe/Rome')).date().isoformat()
            if parse_datetime(old.get('last')) else None)
        if observed is None or observed.astimezone(ZoneInfo('Europe/Rome')).date().isoformat() != today:
            continue
        peak = number_value(old.get('gust_day_max_kmh')) if old_day == today else None
        peak_at = old.get('gust_day_max_at') if old_day == today else None
        direct_peak = number_value(row.get('gust_day_max_kmh'))
        station_id = str(row.get('station_id') or '')
        provider_daily_gust = (
            station_id.endswith('-weatherlink') or station_id in {
                'domusnovas-meteo', 'liceo-alberti-cagliari', 'iglesias-marco-polo-ecowitt', 'domusnovas-meteonovas-ecowitt',
                'quartu-quartumeteo', 'desulo-bakumeteo', 'decimomannu-meteoproject',
                'siniscola-la-caletta', 'alghero-punta-negra', 'sant-antioco', 'isola-rossa',
                'laconimeteo', 'serramannameteo',
            } or station_id.startswith(('oroseimeteo-', 'meanasardometeo-'))
        )
        if direct_peak is None and provider_daily_gust:
            direct_peak = number_value(row.get('gust_kmh'))
            if direct_peak is not None:
                row['gust_day_source'] = 'provider_reported_daily'
        if observed is None or observed.astimezone(ZoneInfo('Europe/Rome')).date().isoformat() != today:
            continue
        if direct_peak is not None:
            peak = max(v for v in (peak, direct_peak) if v is not None)
            row['gust_day_source'] = row.get('gust_day_source') or 'provider_reported_daily'
        elif row.get('gust_kmh_semantics') == 'instantaneous':
            gust = number_value(row.get('gust_kmh'))
            if gust is not None and (peak is None or gust > peak):
                peak, peak_at = gust, observed.isoformat()
            row['gust_day_source'] = 'network_sampled_observation'
        row['gust_day_max_kmh'] = peak
        row['gust_day_max_at'] = peak_at
        row['gust_day'] = today
    print(f'Refreshed {fresh}/{len(sources)} stations; {len(failures)} provider(s) failed after retries')
    return dict(source='Stazioni amatoriali · Sardegna Clima / WeatherLink / Ecowitt / Panoramicams / Domusnovas Meteo / OroseiMeteo / QuartuMeteo / TonaraMeteo / LaconiMeteo / SerramannaMeteo / MeanaSardoMeteo',
                generated_at=datetime.now(timezone.utc).isoformat(), stations=rows, errors=failures)


def main():
    try:
        previous = json.loads(OUTPUT.read_text())
    except (OSError, ValueError):
        previous = {}
    payload = collect([('domusnovas-meteo', fetch_domusnovas), ('domusnovas-meteonovas-ecowitt', fetch_meteonovas), ('liceo-alberti-cagliari', fetch_alberti), ('geremeas-weatherlink', fetch_geremeas), ('olbia-weatherlink', fetch_olbia), ('porto-rafael-weatherlink', fetch_porto_rafael), ('monte-lusei-weatherlink', fetch_lusei), ('collinas-weatherlink', fetch_collinas), ('costa-corallina-weatherlink', fetch_corallina), ('uta-weatherlink', fetch_uta), ('iglesias-marco-polo-ecowitt', fetch_iglesias), ('quartu-quartumeteo', fetch_quartumeteo), ('desulo-bakumeteo', fetch_desulo), ('bitti-sardegna-clima', fetch_bitti), ('chia-meteochia', fetch_chia), ('san-sperate-meteolive', fetch_san_sperate), ('sinnai-meteosinnai', fetch_sinnai), ('santantioco-meteo2', fetch_santantioco_centro), ('guspini-meteocloud-810', fetch_meteocloud_guspini), ('carbonia-meteocloud-630', lambda: fetch_meteocloud(630)), ('carbonia-meteocloud-803', lambda: fetch_meteocloud(803)), ('carbonia-meteocloud-802', lambda: fetch_meteocloud(802)), ('musei-meteocloud-809', lambda: fetch_meteocloud(809)), ('iglesias-meteocloud-807', lambda: fetch_meteocloud(807)), ('iglesias-meteocloud-806', lambda: fetch_meteocloud(806)), ('perdaxius-meteocloud-804', lambda: fetch_meteocloud(804)), ('santanna-arresi-meteocloud-652', lambda: fetch_meteocloud(652)), ('santadi-meteocloud-801', lambda: fetch_meteocloud(801)), ('santadi-meteocloud-800', lambda: fetch_meteocloud(800)), ('villamassargia-meteocloud-805', lambda: fetch_meteocloud(805)), ('sanluri-meteocloud-665', lambda: fetch_meteocloud(665)), ('carbonia-meteocloud-287', lambda: fetch_meteocloud(287)), ('san-giovanni-suergiu-meteocloud-381', lambda: fetch_meteocloud(381)), ('santantioco-meteocloud-383', lambda: fetch_meteocloud(383)), ('assemini-meteocloud-473', lambda: fetch_meteocloud(473)), ('cagliari-genneruxi-meteocloud-627', lambda: fetch_meteocloud(627)), ('guasila-meteocloud-651', lambda: fetch_meteocloud(651)), ('capoterra-frutti-doro-meteocloud-634', lambda: fetch_meteocloud(634)), ('goni-meteocloud-820', lambda: fetch_meteocloud(820)), ('dorgali-concaedonnu-meteocloud-657', lambda: fetch_meteocloud(657)), ('nuoro-noddule-meteocloud-821', lambda: fetch_meteocloud(821)), ('ovodda-murunzone-meteocloud-648', lambda: fetch_meteocloud(648)), ('tertenia-sa-focixedda-meteocloud-654', lambda: fetch_meteocloud(654)), ('triei-meteocloud-656', lambda: fetch_meteocloud(656)), ('abbasanta-meteocloud-818', lambda: fetch_meteocloud(818)), ('boroneddu-meteocloud-817', lambda: fetch_meteocloud(817)), ('busachi-perda-ispanu-meteocloud-647', lambda: fetch_meteocloud(647)), ('laconi-santa-sofia-meteocloud-638', lambda: fetch_meteocloud(638)), ('nughedu-santa-vittoria-meteocloud-819', lambda: fetch_meteocloud(819)), ('oristano-agro-meteocloud-646', lambda: fetch_meteocloud(646)), ('paulilatino-meteocloud-816', lambda: fetch_meteocloud(816)), ('santa-giusta-meteocloud-815', lambda: fetch_meteocloud(815)), ('terralba-pauli-camedda-meteocloud-811', lambda: fetch_meteocloud(811)), ('villaurbana-meteocloud-814', lambda: fetch_meteocloud(814)), ('alghero-viale-europa-meteocloud-631', lambda: fetch_meteocloud(631)), ('arzachena-mascaratu-meteocloud-641', lambda: fetch_meteocloud(641)), ('benetutti-meteocloud-822', lambda: fetch_meteocloud(822)), ('calangianus-tondini-meteocloud-662', lambda: fetch_meteocloud(662)), ('olbia-punta-protea-meteocloud-660', lambda: fetch_meteocloud(660)), ('olbia-via-virgilio-meteocloud-629', lambda: fetch_meteocloud(629)), ('olmedo-meteocloud-644', lambda: fetch_meteocloud(644)), ('osilo-san-valentino-meteocloud-826', lambda: fetch_meteocloud(826)), ('ozieri-manneddu-meteocloud-823', lambda: fetch_meteocloud(823)), ('ploaghe-bilione-meteocloud-825', lambda: fetch_meteocloud(825)), ('porto-torres-meteocloud-632', lambda: fetch_meteocloud(632)), ('santantonio-di-gallura-meteocloud-661', lambda: fetch_meteocloud(661)), ('santa-teresa-gallura-meteocloud-642', lambda: fetch_meteocloud(642)), ('badesi-meteocloud-643', lambda: fetch_meteocloud(643)), ('villanova-monteleone-meteocloud-645', lambda: fetch_meteocloud(645)), ('villacidro-meteoman', fetch_meteoman), ('decimomannu-meteoproject', fetch_decimomannu), ('siniscola-la-caletta', fetch_caletta), ('alghero-punta-negra', fetch_punta_negra), ('sant-antioco', fetch_sant_antioco), ('isola-rossa', fetch_isola_rossa)] + [(station['station_id'], lambda station=station: fetch_panoramicams(station)) for station in PANORAMICAMS_STATIONS] + [('tonarameteo', fetch_tonara), ('laconimeteo', fetch_laconi), ('serramannameteo', fetch_serramanna), ('meanasardometeo-peldu-murone', fetch_meana), ('meanasardometeo-nolza', fetch_nolza), ('meanasardometeo-santelias', fetch_santelias)] + [('oroseimeteo-' + key, lambda key=key: fetch_oroseimeteo(key)) for key in OROSEIMETEO_STATIONS], previous)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
    for row in payload['stations']:
        print(row['station_id'], row['last'])
    if payload['errors']:
        print('Sources temporarily unavailable:', payload['errors'])


if __name__ == '__main__':
    main()
