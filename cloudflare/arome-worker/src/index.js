const ORIGIN = "https://matteotidili.github.io";
const GH_RELEASES = "https://github.com/matteotidili/sardegna-meteolive-data/releases/download";
const RELEASE_ASSET_HOSTS = new Set(["release-assets.githubusercontent.com"]);
const PARAMETERS = new Set([
  "t2m", "tmaxrun", "tminrun", "windchill", "humidex", "td2m", "rh2m",
  "wind10", "winddir10", "gust10", "gustmaxrun", "cape", "pressure_sfc",
  "cloud_low", "cloud_mid", "cloud_high", "sim_refl", "rain_acc",
  "rain_liquid_acc", "rain_1h", "snow_1h", "graupel_1h", "snow_acc",
  "graupel_acc", "frozen_acc", "precip_phase", "sim_ir", "precip_1h",
]);

function corsHeaders(origin) {
  const headers = new Headers({
    "Access-Control-Allow-Origin": origin === ORIGIN ? ORIGIN : "null",
    "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
    "Access-Control-Allow-Headers": "Range, If-Range",
    "Access-Control-Expose-Headers": "Accept-Ranges, Content-Length, Content-Range, ETag, Last-Modified",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin, Range",
  });
  return headers;
}

function pathParts(url) {
  const match = url.pathname.match(/^\/numeric\/(arome-numeric-(\d{8}T(?:\d{2}|\d{6})Z)(?:-r\d+|-h(\d{2})-(\d{2}))?)\/(arome-([a-z0-9_]+)-(\d{8}T(?:\d{2}|\d{6})Z)(?:-h(\d{2})-(\d{2}))?\.(pack|index\.json))$/);
  if (!match || match[2] !== match[7] || !PARAMETERS.has(match[6])) return null;
  const tagShard = match[3] ? `${match[3]}-${match[4]}` : null;
  const fileShard = match[8] ? `${match[8]}-${match[9]}` : null;
  if (tagShard !== fileShard) return null;
  return { tag: match[1], filename: match[5] };
}

function response(status, body, origin, extra = {}) {
  const headers = corsHeaders(origin);
  for (const [key, value] of Object.entries(extra)) headers.set(key, value);
  return new Response(body, { status, headers });
}

function rangeAllowed(value) {
  if (!value) return true;
  const match = value.match(/^bytes=(\d+)-(\d+)$/);
  if (!match) return false;
  const start = Number(match[1]);
  const end = Number(match[2]);
  return Number.isSafeInteger(start) && Number.isSafeInteger(end) && end >= start && end - start < 2 * 1024 * 1024;
}

async function fetchReleaseAsset(tag, filename, request) {
  const range = request.headers.get("Range");
  const headers = new Headers();
  if (range) headers.set("Range", range);
  const ifRange = request.headers.get("If-Range");
  if (ifRange) headers.set("If-Range", ifRange);
  const method = request.method;
  const initialUrl = `${GH_RELEASES}/${encodeURIComponent(tag)}/${encodeURIComponent(filename)}`;
  const first = await fetch(initialUrl, { method, headers, redirect: "manual" });
  let upstream = first;

  if ([301, 302, 303, 307, 308].includes(first.status)) {
    const location = first.headers.get("Location");
    if (!location) return new Response(null, { status: 502 });
    const target = new URL(location, initialUrl);
    if (!RELEASE_ASSET_HOSTS.has(target.hostname) || target.protocol !== "https:") {
      return new Response(null, { status: 502 });
    }
    upstream = await fetch(target.toString(), { method, headers, redirect: "manual" });
  }

  const allowedStatus = method === "HEAD" ? [200, 206, 404, 416] : [200, 206, 404, 416];
  if (!allowedStatus.includes(upstream.status)) return new Response(null, { status: upstream.status >= 400 ? upstream.status : 502 });
  if (range) {
    const requested = range.match(/^bytes=(\d+)-(\d+)$/);
    const actual = upstream.headers.get("Content-Range")?.match(/^bytes (\d+)-(\d+)\/(\d+|\*)$/);
    const contentLength = Number(upstream.headers.get("Content-Length"));
    const expectedStart = requested ? Number(requested[1]) : -1;
    const expectedEnd = requested ? Number(requested[2]) : -1;
    const actualStart = actual ? Number(actual[1]) : -1;
    const actualEnd = actual ? Number(actual[2]) : -1;
    if (upstream.status !== 206 || !actual || actualStart !== expectedStart || actualEnd > expectedEnd
      || actualEnd < actualStart || contentLength !== actualEnd - actualStart + 1) {
      await upstream.body?.cancel();
      return new Response(null, { status: 502 });
    }
  }
  const out = new Headers();
  for (const name of ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "ETag", "Last-Modified"]) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  if (!out.has("Accept-Ranges")) out.set("Accept-Ranges", "bytes");
  out.set("Cache-Control", [200, 206].includes(upstream.status)
    ? "public, max-age=31536000, immutable"
    : "no-store");
  return new Response(method === "HEAD" ? null : upstream.body, { status: upstream.status, headers: out });
}

export default {
  async fetch(request) {
    const origin = request.headers.get("Origin") || "";
    if (request.method === "OPTIONS") {
      if (origin !== ORIGIN) return response(403, "Origin not allowed", origin);
      return response(204, null, origin);
    }
    if (origin && origin !== ORIGIN) return response(403, "Origin not allowed", origin);
    if (!["GET", "HEAD"].includes(request.method)) return response(405, "Method not allowed", origin, { Allow: "GET, HEAD, OPTIONS" });
    const resource = pathParts(new URL(request.url));
    if (!resource) return response(404, "Unknown AROME asset", origin);
    if (!rangeAllowed(request.headers.get("Range"))) return response(416, "A single bounded byte range is required", origin, { "Accept-Ranges": "bytes" });
    try {
      const upstream = await fetchReleaseAsset(resource.tag, resource.filename, request);
      const headers = corsHeaders(origin);
      upstream.headers.forEach((value, key) => headers.set(key, value));
      headers.set("Access-Control-Allow-Origin", origin === ORIGIN ? ORIGIN : "*");
      headers.set("Access-Control-Expose-Headers", "Accept-Ranges, Content-Length, Content-Range, ETag, Last-Modified");
      headers.set("Vary", "Origin, Range");
      return new Response(upstream.body, { status: upstream.status, headers });
    } catch (error) {
      return response(502, "AROME upstream unavailable", origin, { "Cache-Control": "no-store" });
    }
  },
};

export { pathParts, rangeAllowed };
