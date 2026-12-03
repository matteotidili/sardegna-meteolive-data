const ORIGIN = "https://matteotidili.github.io";
const GH_RELEASES = "https://github.com/matteotidili/sardegna-meteolive-data/releases/download";
const ASSET_HOSTS = new Set(["release-assets.githubusercontent.com"]);
const PARAMETERS = new Set(["t2m","tmaxrun","tminrun","windchill","humidex","td2m","rh2m","wind10","winddir10","gust10","gustmaxrun","cape","pressure_sfc","cloud_low","cloud_mid","cloud_high","sim_refl","rain_acc","rain_liquid_acc","rain_1h","snow_1h","graupel_1h","snow_acc","graupel_acc","frozen_acc","precip_phase","sim_ir","precip_1h"]);

function cors(origin) {
  const h = new Headers({"Access-Control-Allow-Methods":"GET, HEAD, OPTIONS","Access-Control-Allow-Headers":"Range, If-Range","Access-Control-Expose-Headers":"Accept-Ranges, Content-Length, Content-Range, ETag, Last-Modified","Access-Control-Max-Age":"86400","Vary":"Origin, Range"});
  if (origin === ORIGIN) h.set("Access-Control-Allow-Origin", ORIGIN);
  return h;
}
function reply(status, body, origin, extra = {}) {
  const headers = cors(origin);
  for (const [k,v] of Object.entries(extra)) headers.set(k,v);
  return new Response(body, {status, headers});
}
function asset(url) {
  const m = url.pathname.match(/^\/numeric\/(arome-numeric-(\d{8}T\d{2}(?:\d{4})?Z)(?:-r\d+)?)\/(arome-([a-z0-9_]+)-(\d{8}T\d{2}(?:\d{4})?Z)\.(pack|index\.json))$/);
  return m && m[2] === m[5] && PARAMETERS.has(m[4]) ? {tag:m[1], filename:m[3]} : null;
}
function rangeOk(value) {
  if (!value) return true;
  const m = value.match(/^bytes=(\d+)-(\d+)$/);
  return !!m && Number.isSafeInteger(+m[1]) && Number.isSafeInteger(+m[2]) && +m[2] >= +m[1] && +m[2] - +m[1] < 2*1024*1024;
}
async function fetchAsset(a, request) {
  const headers = new Headers();
  for (const name of ["Range","If-Range"]) { const v=request.headers.get(name); if(v) headers.set(name,v); }
  const url = GH_RELEASES + "/" + encodeURIComponent(a.tag) + "/" + encodeURIComponent(a.filename);
  let up = await fetch(url,{method:request.method,headers,redirect:"manual"});
  if ([301,302,303,307,308].includes(up.status)) {
    const loc=up.headers.get("Location"); if(!loc) return new Response(null,{status:502});
    const target=new URL(loc,url);
    if(target.protocol!=="https:" || !ASSET_HOSTS.has(target.hostname)) return new Response(null,{status:502});
    up=await fetch(target,{method:request.method,headers,redirect:"manual"});
  }
  if (![200,206,404,416].includes(up.status)) return new Response(null,{status:up.status>=400?up.status:502});
  const requested=request.headers.get("Range");
  if(requested) {
    const q=requested.match(/^bytes=(\d+)-(\d+)$/), r=up.headers.get("Content-Range")?.match(/^bytes (\d+)-(\d+)\/(\d+|\*)$/);
    const n=Number(up.headers.get("Content-Length"));
    if(up.status!==206 || !q || !r || +r[1]!==+q[1] || +r[2]>+q[2] || +r[2]<+r[1] || n!==+r[2]-+r[1]+1) { await up.body?.cancel(); return new Response(null,{status:502}); }
  }
  const out=new Headers();
  for(const name of ["Content-Type","Content-Length","Content-Range","Accept-Ranges","ETag","Last-Modified"]) { const v=up.headers.get(name); if(v) out.set(name,v); }
  if(!out.has("Accept-Ranges")) out.set("Accept-Ranges","bytes");
  out.set("Cache-Control",[200,206].includes(up.status)?"public, max-age=31536000, immutable":"no-store");
  return new Response(request.method==="HEAD"?null:up.body,{status:up.status,headers:out});
}
export default { async fetch(request) {
  const origin=request.headers.get("Origin")||"";
  if(origin && origin!==ORIGIN) return reply(403,"Origin not allowed",origin);
  if(request.method==="OPTIONS") return origin===ORIGIN?reply(204,null,origin):reply(403,"Origin not allowed",origin);
  if(!["GET","HEAD"].includes(request.method)) return reply(405,"Method not allowed",origin,{Allow:"GET, HEAD, OPTIONS"});
  const a=asset(new URL(request.url)); if(!a) return reply(404,"Unknown AROME asset",origin);
  if(!rangeOk(request.headers.get("Range"))) return reply(416,"A single bounded byte range is required",origin,{"Accept-Ranges":"bytes"});
  try {
    const up=await fetchAsset(a,request), headers=cors(origin);
    up.headers.forEach((v,k)=>headers.set(k,v));
    if(origin!==ORIGIN) headers.delete("Access-Control-Allow-Origin");
    headers.set("Vary","Origin, Range");
    return new Response(up.body,{status:up.status,headers});
  } catch { return reply(502,"AROME upstream unavailable",origin,{"Cache-Control":"no-store"}); }
} };
export { asset, rangeOk };
export { asset as pathParts, rangeOk as rangeAllowed };
