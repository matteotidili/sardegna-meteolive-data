/**
 * Sardegna MeteoLive — orologio esterno per il monitoraggio delle stazioni.
 * Il Worker avvia solo il monitor GitHub; i collector Python restano su Actions.
 */
const REPOSITORY = 'matteotidili/sardegna-meteolive-data';
const API_BASE = 'https://api.github.com/repos/' + REPOSITORY;
const MONITOR_WORKFLOW = 'monitor-station-health.yml';
const RECENT_COMPLETION_MINUTES = 4;
const MAX_QUEUE_AGE_MINUTES = 15;

export function minutesOld(timestamp, nowMs) {
  const parsed = Date.parse(timestamp);
  if (!Number.isFinite(parsed)) return Infinity;
  return Math.max(0, (nowMs - parsed) / 60000);
}

async function github(env, path, fetchImpl, init = {}) {
  const response = await fetchImpl(API_BASE + path, {
    ...init,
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
    '/actions/workflows/' + MONITOR_WORKFLOW + '/runs?per_page=10', fetchImpl);
  const recent = (runs.workflow_runs || []).find(run => {
    // Do not let an orphaned queued run suppress monitoring indefinitely.
    // A new dispatch is rate-limited by the presence of a fresh queued run.
    if (run.status === 'in_progress') return true;
    if (['queued', 'requested', 'waiting', 'pending'].includes(run.status)) {
      return minutesOld(run.created_at, nowMs) < MAX_QUEUE_AGE_MINUTES;
    }
    return run.status === 'completed'
      && minutesOld(run.created_at, nowMs) < RECENT_COMPLETION_MINUTES;
  });
  if (recent) {
    const outcome = recent.status === 'completed' ? 'monitor_recent' : 'monitor_pending';
    console.log(JSON.stringify({workflow:MONITOR_WORKFLOW,outcome,created_at:recent.created_at}));
    return {workflow:MONITOR_WORKFLOW,outcome};
  }

  await github(env, '/actions/workflows/' + MONITOR_WORKFLOW + '/dispatches', fetchImpl,
    {method:'POST',body:JSON.stringify({ref:'main'})});
  console.log(JSON.stringify({workflow:MONITOR_WORKFLOW,outcome:'monitor_dispatched'}));
  return {workflow:MONITOR_WORKFLOW,outcome:'monitor_dispatched'};
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(ensureMonitorRun(env));
  },
};
