/**
 * Sardegna MeteoLive — orologio esterno per il monitoraggio delle stazioni.
 * Il Worker avvia solo il monitor GitHub; i collector Python restano su Actions.
 */
const REPOSITORY = 'matteotidili/sardegna-meteolive-data';
const API_BASE = 'https://api.github.com/repos/' + REPOSITORY;
const MONITOR_WORKFLOW = 'monitor-station-health.yml';
const RECENT_COMPLETION_MINUTES = 4;


export function minutesOld(timestamp, nowMs) {
  const parsed = Date.parse(timestamp);
  if (!Number.isFinite(parsed)) return Infinity;
  return Math.max(0, (nowMs - parsed) / 60000);
}

async function github(env, path, fetchImpl, init = {}) {
  const response = await fetchImpl(API_BASE + path, {
    ...init,
    signal: AbortSignal.timeout(12000),
    headers: {
      'Accept':'application/vnd.github+json',
      'Authorization':'Bearer ' + env.GITHUB_ACTIONS_TOKEN,
      'User-Agent':'sardegna-meteolive-station-watchdog',
      'X-GitHub-Api-Version':'2022-11-28',
      ...(init.body ? {'Content-Type':'application/json'} : {}),
    },
  });
  if (!response.ok) throw new Error('GitHub API ' + path.split('?')[0] + ': HTTP ' + response.status);
  if (response.status === 204) return null;
  return response.json();
}

export async function ensureMonitorRun(env, nowMs = Date.now(), fetchImpl = fetch) {
  if (!env?.GITHUB_ACTIONS_TOKEN) throw new Error('Missing GITHUB_ACTIONS_TOKEN secret');
  const runs = await github(env,
    '/actions/workflows/' + MONITOR_WORKFLOW + '/runs?branch=main&per_page=30', fetchImpl);
  if (!Array.isArray(runs?.workflow_runs)) throw new Error('Invalid workflow response');
  // GitHub may retain jobless queued records after newer monitors finish.
  // Never cancel a run. Only disregard a superseded, untouched queue entry.
  const recent = runs.workflow_runs.find(run => {
    if (run.status === 'completed') return false;
    if (run.status !== 'queued' || !run.id || !Number.isFinite(Date.parse(run.updated_at))
        || minutesOld(run.updated_at, nowMs) < 60) return true;
    const newer = runs.workflow_runs.filter(other => other.status === 'completed'
      && other.conclusion === 'success' && Date.parse(other.created_at) > Date.parse(run.updated_at));
    return newer.length < 2;
  })
    ?? runs.workflow_runs.find(run => minutesOld(run.created_at, nowMs) < RECENT_COMPLETION_MINUTES);
  if (recent) {
    const outcome = recent.status === 'completed' ? 'monitor_recent' : 'monitor_pending';

    return {workflow:MONITOR_WORKFLOW,outcome};
  }

  await github(env, '/actions/workflows/' + MONITOR_WORKFLOW + '/dispatches', fetchImpl,
    {method:'POST',body:JSON.stringify({ref:'main'})});

  return {workflow:MONITOR_WORKFLOW,outcome:'monitor_dispatched'};
}

export default {
  async scheduled(controller, env, ctx) {
    const start = Date.now();
    const id = controller.scheduledTime;
    const meta = {id, trigger:'cron', cron:controller.cron, kvOperations:0};
    // Retry on the next tick. A lost POST response is ambiguous.
    controller.noRetry?.();
    ctx.waitUntil(ensureMonitorRun(env, start).then(result => {
      console.log(JSON.stringify({...meta,...result,durationMs:Date.now()-start}));
    }).catch(error => {
      console.error(JSON.stringify({...meta,outcome:'error',durationMs:Date.now()-start}));
      throw error;
    }));
  },
};
