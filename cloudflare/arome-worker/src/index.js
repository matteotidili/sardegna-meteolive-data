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


const SATELLITE_ORIGIN = "https://view.eumetsat.int";
const SATELLITE_KV_PREFIX = "sat/v1/";
const SATELLITE_MAX_VALUE_BYTES = 25 * 1024 * 1024;
const SATELLITE_STORAGE_GUARD_BYTES = 900 * 1024 * 1024;
const SATELLITE_MAX_CAPTURE_TIMES = 7;
const SATELLITE_LAYERS = {
  "ir105": { endpoint: "ir105_hrfi", layer: "mtg_fd:ir105_hrfi", style: "" },
  "ir105-sandwich": { endpoint: "ir105_hrfi", layer: "mtg_fd:ir105_hrfi", style: "mtg_fd_ir105_hrfi_style_02" },
  "vis06": { endpoint: "vis06_hrfi", layer: "mtg_fd:vis06_hrfi", style: "" },
};
const SATELLITE_REGIONS = {
  overview: { bounds: [[29.5, -8], [48.2, 37.5]], width: 2048 },
  sardegna: { bounds: [[37.8, 6.8], [42.4, 11.3]], width: 2048 },
};
const WEB_MERCATOR_RADIUS = 6378137;

function satelliteRegionRequest(region) {
  const [[south, west], [north, east]] = region.bounds;
  const x = (lon) => WEB_MERCATOR_RADIUS * lon * Math.PI / 180;
  const y = (lat) => WEB_MERCATOR_RADIUS * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360));
  const bbox = [x(west), y(south), x(east), y(north)].join(",");
  const ratio = (y(north) - y(south)) / (x(east) - x(west));
  return { bbox, width: region.width, height: Math.round(region.width * ratio) };
}

function satellitePathParts(url) {
  const match = url.pathname.match(/^\/satellite-frame\/(ir105|ir105-sandwich|vis06)\/(overview|sardegna)\/(20\d{6}T\d{4}Z)\.jpg$/);
  return match ? { layer: match[1], region: match[2], compactTime: match[3] } : null;
}

function satelliteIso(compactTime) {
  return compactTime.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})Z$/, "$1-$2-$3T$4:$5:00Z");
}

function satelliteCompactTime(value) {
  return new Date(value).toISOString().slice(0, 16).replace(/[-:]/g, "") + "Z";
}

function satelliteFrameKey(layer, region, compactTime) {
  return SATELLITE_KV_PREFIX + layer + "/" + region + "/" + compactTime + ".jpg";
}

function satelliteSourceUrl(layerKey, regionKey, compactTime) {
  const layer = SATELLITE_LAYERS[layerKey];
  const region = SATELLITE_REGIONS[regionKey];
  if (!layer || !region) throw new Error("Unknown satellite layer or region");
  const request = satelliteRegionRequest(region);
  const url = new URL(SATELLITE_ORIGIN + "/geoserver/mtg_fd/" + layer.endpoint + "/ows");
  for (const [key, value] of Object.entries({
    service: "WMS", request: "GetMap", version: "1.1.1", layers: layer.layer,
    styles: layer.style, format: "image/jpeg", transparent: "false", srs: "EPSG:3857", bbox: request.bbox,
    width: String(request.width), height: String(request.height), time: satelliteIso(compactTime),
  })) url.searchParams.set(key, value);
  return url.toString();
}

function satelliteLayerTimes(xml, layerName, now = Date.now()) {
  const nameToken = "<Name>" + layerName + "</Name>";
  const nameAt = xml.indexOf(nameToken);
  if (nameAt < 0) return [];
  const start = xml.lastIndexOf("<Layer", nameAt);
  const end = xml.indexOf("</Layer>", nameAt);
  if (start < 0 || end < 0) return [];
  const layer = xml.slice(start, end);
  const dimensions = [...layer.matchAll(/<Dimension\b[^>]*name=["']time["'][^>]*>([\s\S]*?)<\/Dimension>/gi)];
  const raw = dimensions.at(-1)?.[1]?.replace(/&amp;/g, "&").trim();
  if (!raw) return [];
  const interval = raw.match(/(\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?Z)\/(\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?Z)\/PT(\d+)M/i);
  let times = [];
  if (interval) {
    const from = Date.parse(interval[1]), through = Math.min(Date.parse(interval[2]), now);
    const step = Number(interval[3]) * 60_000;
    if (Number.isFinite(from) && Number.isFinite(through) && step > 0) {
      const first = Math.max(from, through - 180 * 60_000);
      const aligned = from + Math.ceil((first - from) / step) * step;
      for (let t = aligned; t <= through; t += step) times.push(new Date(t).toISOString());
    }
  } else {
    times = raw.split(",").map((x) => x.trim()).filter((x) => Number.isFinite(Date.parse(x)) && Date.parse(x) <= now
      && Date.parse(x) >= now - 180 * 60_000);
  }
  return [...new Set(times)].sort((a, b) => Date.parse(b) - Date.parse(a));
}

async function captureSatelliteFrames(env, now = Date.now()) {
  if (!env.SATELLITE_FRAMES) throw new Error("SATELLITE_FRAMES KV binding missing");
  const capsResponse = await fetch("https://view.eumetsat.int/geoserver/ows?service=WMS&request=GetCapabilities&version=1.3.0", {
    cf: { cacheTtl: 300, cacheEverything: true },
  });
  if (!capsResponse.ok) throw new Error("EUMETView capabilities HTTP " + capsResponse.status);
  const xml = await capsResponse.text();
  const times = satelliteLayerTimes(xml, "mtg_fd:ir105_hrfi", now).slice(0, 18);
  const listing = await env.SATELLITE_FRAMES.list({ prefix: SATELLITE_KV_PREFIX });
  const entries = listing.keys ?? [];
  const existing = new Set(entries.map((x) => x.name));
  const live = new Set(times.map((time) => satelliteCompactTime(time)));
  const expired = entries.filter((entry) => {
    const part = entry.name.match(/\/(20\d{6}T\d{4}Z)\.jpg$/);
    return part && !live.has(part[1]);
  });
  for (const entry of expired.slice(0, 24)) await env.SATELLITE_FRAMES.delete(entry.name);

  let storedBytes = entries.reduce((sum, item) => sum + Number(item.metadata?.bytes ?? 0), 0);
  let stored = 0, skipped = 0;
  const captureTimes = times.filter((time) => {
    const compact = satelliteCompactTime(time);
    return Object.keys(SATELLITE_LAYERS).some((layer) => Object.keys(SATELLITE_REGIONS)
      .some((region) => !existing.has(satelliteFrameKey(layer, region, compact))));
  }).slice(0, SATELLITE_MAX_CAPTURE_TIMES);
  // Six requests per timestamp (three render styles across two fixed extents).
  // Seven timestamps plus GetCapabilities stays below the Free Worker subrequest cap.
  for (const time of captureTimes) {
    const compact = satelliteCompactTime(time);
    for (const layerKey of Object.keys(SATELLITE_LAYERS)) {
      for (const regionKey of Object.keys(SATELLITE_REGIONS)) {
        const key = satelliteFrameKey(layerKey, regionKey, compact);
        if (existing.has(key)) continue;
        try {
          const response = await fetch(satelliteSourceUrl(layerKey, regionKey, compact), { cf: { cacheTtl: 0 } });
          const contentType = response.headers.get("Content-Type") ?? "";
          if (!response.ok || !contentType.toLowerCase().startsWith("image/")) { skipped++; continue; }
          const bytes = new Uint8Array(await response.arrayBuffer());
          if (bytes.length < 4 || bytes.length > SATELLITE_MAX_VALUE_BYTES || bytes[0] !== 0xff || bytes[1] !== 0xd8 || bytes[2] !== 0xff) { skipped++; continue; }
          if (storedBytes + bytes.length > SATELLITE_STORAGE_GUARD_BYTES) { skipped++; continue; }
          const region = SATELLITE_REGIONS[regionKey];
          const request = satelliteRegionRequest(region);
          await env.SATELLITE_FRAMES.put(key, bytes, { metadata: { bytes: bytes.length, contentType: "image/jpeg", time, layer: layerKey, region: regionKey, bounds: region.bounds, width: request.width, height: request.height, projection: "EPSG:3857" } });
          storedBytes += bytes.length;
          existing.add(key);
          stored++;
        } catch { skipped++; }
      }
    }
  }
  return { stored, skipped, availableTimes: times.length, expired: Math.min(expired.length, 24), storedBytes };
}

async function satelliteFrameResponse(request, env, resource, origin) {
  const key = satelliteFrameKey(resource.layer, resource.region, resource.compactTime);
  try {
    const frame = await env.SATELLITE_FRAMES?.get(key, { type: "stream" });
    if (frame) {
      const headers = corsHeaders(origin);
      headers.set("Content-Type", "image/jpeg");
      headers.set("Cache-Control", "public, max-age=3600, immutable");
      headers.set("X-Satellite-Frame", resource.compactTime);
      return new Response(request.method === "HEAD" ? null : frame, { status: 200, headers });
    }
  } catch { /* KV/free-tier hiccup falls through to the source image. */ }
  const fallback = satelliteSourceUrl(resource.layer, resource.region, resource.compactTime);
  const headers = corsHeaders(origin);
  headers.set("Location", fallback);
  headers.set("Cache-Control", "no-store");
  return new Response(null, { status: 302, headers });
}

export default {
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(captureSatelliteFrames(env).catch((error) => console.error("Satellite archive update failed:", error?.message ?? error)));
  },
  async fetch(request, env = {}) {
    const origin = request.headers.get("Origin") || "";
    if (request.method === "OPTIONS") {
      if (origin !== ORIGIN) return response(403, "Origin not allowed", origin);
      return response(204, null, origin);
    }
    if (origin && origin !== ORIGIN) return response(403, "Origin not allowed", origin);
    if (!["GET", "HEAD"].includes(request.method)) return response(405, "Method not allowed", origin, { Allow: "GET, HEAD, OPTIONS" });
    const url = new URL(request.url);
    const satelliteResource = satellitePathParts(url);
    if (satelliteResource) {
      if (request.method === "OPTIONS") return response(204, null, origin);
      return satelliteFrameResponse(request, env, satelliteResource, origin);
    }
    const resource = pathParts(url);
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

export { pathParts, rangeAllowed, satellitePathParts, satelliteLayerTimes, satelliteSourceUrl, captureSatelliteFrames };
