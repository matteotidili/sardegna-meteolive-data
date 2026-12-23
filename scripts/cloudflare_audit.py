"""Read-only deployment and account KV audit. Never print API bodies or credentials."""
import json, os, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from collections import Counter

account = os.environ['CF_ACCOUNT']
base = 'https://api.cloudflare.com/client/v4/'
def call(path, body=None, token='CF_TOKEN'):
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body else None,
        {'Authorization': 'Bearer ' + os.environ[token], 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        print('HTTP', e.code, path.split('/')[-1])
        return {}

for name, token in [('arome','CF_TOKEN'),('watchdog','CF_STATION')]:
    path = f'accounts/{account}/workers/scripts/sardegna-meteolive-{name}/'
    for part in ('schedules','deployments','settings'):
        res = call(path+part,token=token).get('result') or {}
        if part == 'schedules':
            print(name,part,[x['cron'] for x in res.get('schedules',[])])
        elif part == 'deployments':
            print(name,part,[[(v['version_id'],v['percentage']) for v in x['versions']]
                             for x in res.get('deployments',[])[:2]])
        else:
            print(name,part,res.get('compatibility_date'),res.get('observability',{}),
                  [(b['type'],b.get('name')) for b in res.get('bindings',[]) if b['type'] in
                  ('kv_namespace','durable_object_namespace')])

now=datetime.now(timezone.utc).replace(microsecond=0)
start=now.replace(hour=0,minute=0,second=0)
for a,b in [(start-timedelta(days=1),start),(start,now),(now-timedelta(hours=24),now)]:
    query="""query($id:String!, $a:Time!, $b:Time!) {
      viewer { accounts(filter:{ accountTag:$id }) {
        kvOperationsAdaptiveGroups(limit:1000,filter:{datetime_geq:$a,datetime_lt:$b}) {
          dimensions { actionType responseStatusCode result }
          sum { requests }
        }
      } }
    }"""
    r=call('graphql',dict(query=query,variables=dict(id=account,a=a.isoformat(),b=b.isoformat())))
    if not r.get('data') or r.get('errors'):
        errors=r.get('errors') or [{}]
        print('Analytics unavailable:',str(errors[0].get('message','denied')).replace(account,'***')[:180])
        break
    total=Counter()
    for row in r['data']['viewer']['accounts'][0]['kvOperationsAdaptiveGroups']:
        d=row['dimensions']
        total[(d['actionType'],d['responseStatusCode'],d['result'])]+=row['sum']['requests']
    print('Account UTC',a,b,dict(total))
