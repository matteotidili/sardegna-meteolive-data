import test from 'node:test';
import assert from 'node:assert/strict';
import {ensureMonitorRun, minutesOld} from '../src/worker.js';

const now = Date.parse('2026-11-09T12:30:00Z');
const env = {GITHUB_ACTIONS_TOKEN:'test-token-not-real'};
const runsUrl = '/actions/workflows/monitor-station-health.yml/runs?branch=main&per_page=30';
const dispatchUrl = '/actions/workflows/monitor-station-health.yml/dispatches';

function fakeFetch(runs=[], dispatches=[], failureStatus=null) {
  return async (url, init={}) => {
    if (failureStatus) return new Response('failure',{status:failureStatus});
    assert.match(url,/sardegna-meteolive-data\/actions\/workflows\/monitor-station-health\.yml/);
    assert.equal(new Headers(init.headers).get('authorization'),'Bearer test-token-not-real');
    if (url.endsWith(runsUrl)) return Response.json({workflow_runs:runs});
    if (url.endsWith(dispatchUrl) && init.method==='POST') {
      dispatches.push(JSON.parse(init.body));
      return new Response(null,{status:204});
    }
    throw new Error('Unexpected request: '+url);
  };
}

test('normalizza età e timestamp non validi',()=>{
  assert.equal(minutesOld('2026-11-09T12:00:00Z',now),30);
  assert.equal(minutesOld(undefined,now),Infinity);
});

test('avvia un solo monitor quando non ci sono run recenti',async()=>{
  const dispatches=[];
  const result=await ensureMonitorRun(env,now,fakeFetch([],dispatches));
  assert.equal(result.outcome,'monitor_dispatched');
  assert.deepEqual(dispatches,[{ref:'main'}]);
});

test('non sovrappone un monitor in esecuzione o una richiesta recente',async()=>{
  for(const status of ['queued','requested','waiting','pending','in_progress']){
    const dispatches=[];
    const result=await ensureMonitorRun(env,now,fakeFetch([
      {status,created_at:'2026-11-09T12:25:00Z'}
    ],dispatches));
    assert.equal(result.outcome,'monitor_pending');
    assert.deepEqual(dispatches,[]);
  }
});

test('una coda vecchia non viene sostituita',async()=>{
  const dispatches=[];
  const result=await ensureMonitorRun(env,now,fakeFetch([
    {status:'completed',created_at:'2026-11-09T12:20:00Z'},
    {status:'queued',created_at:'2026-11-09T10:00:00Z'}
  ],dispatches));
  assert.equal(result.outcome,'monitor_pending');
  assert.deepEqual(dispatches,[]);
});

test('una nuova coda evita ripetizioni mentre esiste una coda orfana',async()=>{
  const dispatches=[];
  const result=await ensureMonitorRun(env,now,fakeFetch([
    {status:'queued',created_at:'2026-11-09T12:29:00Z'},
    {status:'queued',created_at:'2026-11-09T10:00:00Z'}
  ],dispatches));
  assert.equal(result.outcome,'monitor_pending');
  assert.deepEqual(dispatches,[]);
});

test('un monitor in esecuzione non viene sovrapposto neppure dopo 15 minuti',async()=>{
  const dispatches=[];
  const result=await ensureMonitorRun(env,now,fakeFetch([
    {status:'in_progress',created_at:'2026-11-09T10:00:00Z'}
  ],dispatches));
  assert.equal(result.outcome,'monitor_pending');
  assert.deepEqual(dispatches,[]);
});

test('applica quattro minuti di cooldown dalla creazione',async()=>{
  const dispatches=[];
  const result=await ensureMonitorRun(env,now,fakeFetch([
    {status:'completed',created_at:'2026-11-09T12:27:00Z'}
  ],dispatches));
  assert.equal(result.outcome,'monitor_recent');
  assert.deepEqual(dispatches,[]);
});

test('riprende il controllo dopo il cooldown',async()=>{
  const dispatches=[];
  const result=await ensureMonitorRun(env,now,fakeFetch([
    {status:'completed',created_at:'2026-11-09T12:25:00Z'}
  ],dispatches));
  assert.equal(result.outcome,'monitor_dispatched');
  assert.deepEqual(dispatches,[{ref:'main'}]);
});

test('interrompe il ciclo se manca il token o GitHub risponde con errore',async()=>{
  await assert.rejects(ensureMonitorRun({},now,fakeFetch()),/Missing GITHUB_ACTIONS_TOKEN/);
  await assert.rejects(ensureMonitorRun(env,now,fakeFetch([],[],403)),/HTTP 403/);
});

test('risposta GitHub incompleta non provoca un dispatch',async()=>{
  await assert.rejects(ensureMonitorRun(env,now,async()=>Response.json({})),/Invalid/);
});

test('una voce ferma superata da due monitor riusciti non blocca il Cron',async()=>{
  const dispatches=[];
  const old={id:1,status:'queued',created_at:'2026-11-09T01:00:00Z',updated_at:'2026-11-09T01:00:01Z'};
  const done=[10,11].map(h=>({status:'completed',conclusion:'success',created_at:'2026-11-09T'+h+':00:00Z'}));
  await ensureMonitorRun(env,now,fakeFetch([old,...done],dispatches));
  assert.equal(dispatches.length,1);
  await ensureMonitorRun(env,now,fakeFetch([old,...done,{status:'in_progress'}],dispatches));
  assert.equal(dispatches.length,1);
});
