"""Collect the public Cagliari Liceo Euclide observations, preserving source time."""
import html
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SOURCE = 'https://www.meteoproject.it/ftp/stazioni/cagliari/index-vuoto.php'


def parse_page(page):
    text = html.unescape(re.sub(r'<[^>]+>', ' ', re.sub(r'<script\b[^>]*>.*?</script>', '', page, flags=re.S)))
    text = ' '.join(text.split())
    match = re.search(r'Dati aggiornati il (\d{2}/\d{2}/\d{2}) alle ore (\d{2}\.\d{2})', text)
    if not match:
        raise ValueError('Missing observation time')
    stamp = datetime.strptime(' '.join(match.groups()), '%d/%m/%y %H.%M').replace(tzinfo=ZoneInfo('Europe/Rome'))
    def number(label):
        found = re.search(label + r'\s*([+-]?\d+(?:[.,]\d+)?)', text)
        return float(found[1].replace(',', '.')) if found else None
    extremes = re.search(r'Estremi Oggi:\s*([\d.,]+)\s*°C\s*\([^)]*\)\s*([\d.,]+)\s*°C', text)
    direction = re.search(r'Velocità attuale:\s*[\d.,]+\s*Km/h\s*([NSEW]+)', text)
    compass = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW']
    row = dict(station_id='cagliari-euclide', name='Cagliari – Liceo Euclide', lat=39.252, lon=9.111, elev=20,
               last=stamp.astimezone(timezone.utc).isoformat(), source_url=SOURCE,
               temp=number('Temperatura:'), rh=number('Umidità:'), wind_kmh=number('Velocità attuale:'),
               wind_dir=compass.index(direction[1])*22.5 if direction and direction[1] in compass else None,
               rain_today=number('Pioggia giorno:'), rain_rate=number('Intensità:'), pressure_hpa=number('Pressione:'),
               tmax=float(extremes[1].replace(',', '.')) if extremes else None,
               tmin=float(extremes[2].replace(',', '.')) if extremes else None,
               gust_kmh=number('Raffica giornaliera:'), observation_type='stazione automatica Davis Vantage Pro 2')
    row['extrema_day'] = stamp.astimezone(ZoneInfo('Europe/Rome')).date().isoformat()
    row['extrema_source'] = 'meteoproject_provider_daily' if row['tmin'] is not None and row['tmax'] is not None else None
    row['tmin_provisional'] = row['tmin'] is None
    row['tmax_provisional'] = row['tmax'] is None
    row['gust_day_max_kmh'] = row['gust_kmh']
    row['gust_day'] = row['extrema_day']
    row['gust_day_source'] = 'meteoproject_provider_daily' if row['gust_kmh'] is not None else None
    if row['temp'] is None:
        raise ValueError('Missing temperature')
    return row


def fetch_latest():
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(SOURCE, headers={
                'User-Agent': 'Mozilla/5.0 (compatible; SardegnaMeteoLive/1.0)',
                'Cache-Control': 'no-cache',
            })
            with urllib.request.urlopen(request, timeout=25) as response:
                row = parse_page(response.read().decode('utf-8'))
            return row
        except Exception as error:
            last_error = error
            if attempt < 2:
                time.sleep((2, 5)[attempt])
    raise RuntimeError(f'MeteoProject source unavailable after 3 attempts: {type(last_error).__name__}') from last_error


def preserve_same_day_values(row, previous):
    """Keep valid extrema/counters through a partial provider refresh."""
    if not isinstance(previous, dict):
        return row
    old_day = previous.get('extrema_day')
    if not old_day and previous.get('last'):
        try:
            old_day = datetime.fromisoformat(previous['last'].replace('Z', '+00:00')).astimezone(ZoneInfo('Europe/Rome')).date().isoformat()
        except (TypeError, ValueError):
            old_day = None
    if old_day != row.get('extrema_day'):
        return row
    for key, fn in (('tmin', min), ('tmax', max), ('rain_today', max), ('gust_day_max_kmh', max)):
        values = []
        for value in (previous.get(key), row.get(key)):
            try:
                number = float(value)
                if number == number:
                    values.append(number)
            except (TypeError, ValueError, OverflowError):
                pass
        if values:
            row[key] = fn(values)
    if previous.get('gust_day_max_kmh') is not None:
        row['gust_day_source'] = 'meteoproject_provider_daily+retained_same_day'
    if previous.get('tmin') is not None or previous.get('tmax') is not None:
        row['extrema_source'] = 'meteoproject_provider_daily+retained_same_day'
    if previous.get('rain_today') is not None:
        row['rain_source'] = 'meteoproject_daily_counter+retained_same_day'
    return row


if __name__ == '__main__':
    row = fetch_latest()
    try:
        old_doc = json.loads(Path('data/meteoproject.json').read_text(encoding='utf-8'))
        old_row = next((item for item in old_doc.get('stations', [])
                        if item.get('station_id') == row['station_id']), None)
    except (OSError, ValueError, TypeError):
        old_row = None
    preserve_same_day_values(row, old_row)
    payload = dict(source='MeteoProject · Liceo Euclide', generated_at=datetime.now(timezone.utc).isoformat(), stations=[row])
    Path('data/meteoproject.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2)+chr(10))
    print('Published observation:', row['last'])
