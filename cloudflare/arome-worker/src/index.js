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
    "Access-Control-Expose-Headers": "Accept-Ranges, Content-Length, Content-Range, ETag, Last-Modified, X-Satellite-Cache, X-Satellite-Frame, X-Satellite-Product, X-Satellite-Source",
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
const SATELLITE_PACK_PREFIX = "sat/v2/";
const SATELLITE_LEGACY_PREFIX = "sat/v1/";
const SATELLITE_MAX_VALUE_BYTES = 25 * 1024 * 1024;
// Cloudflare KV Free includes 1 GB of namespace storage. Leave at least 30%
// unused even if the quota is interpreted as decimal gigabytes.
const SATELLITE_STORAGE_GUARD_BYTES = 650 * 1024 * 1024;
const SATELLITE_MAX_CAPTURE_SUBREQUESTS = 50;
const SATELLITE_SUBREQUEST_HEADROOM = 5;
// Cloudflare Workers KV Free permits 1,000 writes/day. Keep a 100-write
// reserve for overlapping cron captures and other namespace activity. The
// usage record includes package, legacy-TTL, and counter puts.
const SATELLITE_DAILY_WRITE_BUDGET = 1000;
const SATELLITE_CONCURRENT_WRITE_RESERVE = 100;
const SATELLITE_CAPTURE_WRITE_LIMIT = SATELLITE_DAILY_WRITE_BUDGET - SATELLITE_CONCURRENT_WRITE_RESERVE;
const SATELLITE_RETENTION_TTL_SECONDS = 4 * 60 * 60;
const SATELLITE_CRON_INTERVAL_MS = 5 * 60 * 1000;
const SATELLITE_FORMATS = {
  "ir105": { layer: "mtg_fd:ir105_hrfi", endpoint: "mtg_fd/ir105_hrfi", label: "MTG Infrarosso HD", attribution: "© EUMETSAT · MTG FCI HRFI IR10.5 µm", format: "image/jpeg", step_minutes: 10, daytime_only: false, transparent: false, style: "" },
  "vis06": { layer: "mtg_fd:vis06_hrfi", endpoint: "mtg_fd/vis06_hrfi", label: "MTG Visibile HD", attribution: "© EUMETSAT · MTG FCI HRFI VIS0.6 µm", format: "image/jpeg", step_minutes: 10, daytime_only: true, transparent: false, style: "" },
  "sandwich": { layer: "mtg_fd:ir105_hrfi", endpoint: "wms", label: "MTG Sandwich · VIS 0,6 µm + IR 10,5 µm", attribution: "© EUMETSAT · MTG FCI HRFI VIS0.6 µm + IR10.5 µm", format: "image/png", step_minutes: 10, daytime_only: false, transparent: true, style: "mtg_fd_ir105_hrfi_style_02", visibleLayer: "mtg_fd:vis06_hrfi" },
  "rdt": { layer: "msg_fes:rdt", endpoint: "msg_fes/rdt", label: "RDT · Celle temporalesche", attribution: "© EUMETSAT / NWC SAF · Rapidly Developing Thunderstorms", format: "image/png", step_minutes: 15, daytime_only: false, transparent: true, style: "" },
  "geocolour": { layer: "mtg_fd:rgb_geocolour", endpoint: "mtg_fd/rgb_geocolour", label: "MTG GeoColour RGB", attribution: "© EUMETSAT · MTG FCI GeoColour RGB", format: "image/png", step_minutes: 10, daytime_only: false, transparent: false, style: "" },
  "cloudtype": { layer: "mtg_fd:rgb_cloudtype", endpoint: "mtg_fd/rgb_cloudtype", label: "MTG Cloud Type RGB", attribution: "© EUMETSAT · MTG FCI Cloud Type RGB", format: "image/png", step_minutes: 10, daytime_only: true, transparent: true, style: "" },
};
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
  const match = url.pathname.match(/^\/satellite-frame\/(ir105|ir105-sandwich|vis06|sandwich|rdt|geocolour|cloudtype)\/(overview|sardegna)\/(20\d{6}T\d{4}Z)\.(jpg|png)$/);
  if (!match) return null;
  const layer = match[1] === "ir105-sandwich" ? "sandwich" : match[1];
  const product = layer === "sandwich" ? "sandwich" : layer;
  const definition = SATELLITE_FORMATS[product];
  if (!definition || (definition.format === "image/jpeg" ? match[4] !== "jpg" : match[4] !== "png")) return null;
  return { layer: product, region: match[2], compactTime: match[3] };
}

function satelliteDetailPathParts(url, now = Date.now()) {
  const match = url.pathname.match(/^\/satellite-detail\/(ir105|vis06|sandwich|rdt|geocolour|cloudtype)\/(20\d{6}T\d{4}Z)\.(jpg|png)$/);
  if (!match) return null;
  const [product, compactTime, extension] = match.slice(1);
  const definition = SATELLITE_FORMATS[product];
  const expectedExtension = definition?.format === "image/jpeg" ? "jpg" : "png";
  const timeMs = Date.parse(satelliteIso(compactTime));
  if (!definition || extension !== expectedExtension || !Number.isFinite(timeMs)
    || timeMs < now - SATELLITE_RETENTION_TTL_SECONDS * 1000 || timeMs > now + 5 * 60 * 1000) return null;
  const values = url.searchParams.get("bbox")?.split(",").map(Number);
  const width = Number(url.searchParams.get("width"));
  const height = Number(url.searchParams.get("height"));
  if (!values || values.length !== 4 || !values.every(Number.isFinite)
    || !Number.isSafeInteger(width) || !Number.isSafeInteger(height)
    || width !== 2048 || height < 1 || height > 4096 || width * height > 8_388_608) return null;
  const [minX, minY, maxX, maxY] = values;
  const [[south, west], [north, east]] = SATELLITE_REGIONS.overview.bounds;
  const allowed = satelliteRegionRequest({ bounds: [[south, west], [north, east]], width: 2048 });
  const [westM, southM, eastM, northM] = allowed.bbox.split(",").map(Number);
  if (!(minX < maxX && minY < maxY && minX >= westM && maxX <= eastM && minY >= southM && maxY <= northM)) return null;
  return { product, compactTime, width, height, bbox: values.join(",") };
}

function satelliteIso(compactTime) {
  return compactTime.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})Z$/, "$1-$2-$3T$4:$5:00Z");
}

function satelliteCompactTime(value) {
  return new Date(value).toISOString().slice(0, 16).replace(/[-:]/g, "") + "Z";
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

function satellitePackageKey(region, compactTime) {
  return SATELLITE_PACK_PREFIX + region + "/" + compactTime + ".smpk";
}

function satelliteLegacyTtlSeconds(key, now) {
  const match = key.match(/^sat\/v1\/[a-z0-9-]+\/(?:overview|sardegna)\/(20\d{6}T\d{4}Z)\.jpg$/);
  if (!match) return 60;
  const ageSeconds = Math.max(0, Math.floor((now - Date.parse(satelliteIso(match[1]))) / 1000));
  return Math.max(60, Math.min(SATELLITE_RETENTION_TTL_SECONDS,
    SATELLITE_RETENTION_TTL_SECONDS - ageSeconds));
}

async function listSatelliteKeys(kv, prefix) {
  const entries = [];
  let requests = 0;
  let cursor;
  do {
    const listing = await kv.list({ prefix, limit: 1000, ...(cursor ? { cursor } : {}) });
    requests++;
    entries.push(...(listing.keys ?? []));
    cursor = listing.list_complete === false ? listing.cursor : undefined;
    if (listing.list_complete === false && !cursor) throw new Error("Satellite KV listing is incomplete");
  } while (cursor);
  return { entries, requests };
}

function satellitePackSourceUrl(product, regionKey, compactTime) {
  const definition = SATELLITE_FORMATS[product];
  const region = SATELLITE_REGIONS[regionKey];
  if (!definition || !region) throw new Error("Unknown satellite product or region");
  const request = satelliteRegionRequest(region);
  const endpoint = definition.endpoint === "wms" ? "/geoserver/wms" : "/geoserver/" + definition.endpoint + "/ows";
  const url = new URL(SATELLITE_ORIGIN + endpoint);
  for (const [key, value] of Object.entries({
    service: "WMS", request: "GetMap", version: "1.1.1", layers: definition.layer,
    styles: definition.style, format: definition.format, transparent: String(definition.transparent),
    srs: "EPSG:3857", bbox: request.bbox, width: String(request.width), height: String(request.height),
    time: satelliteIso(compactTime),
  })) url.searchParams.set(key, value);
  return url.toString();
}

function satelliteDetailSourceUrl(resource) {
  const definition = SATELLITE_FORMATS[resource.product];
  const endpoint = definition.endpoint === "wms" ? "/geoserver/wms" : "/geoserver/" + definition.endpoint + "/ows";
  const url = new URL(SATELLITE_ORIGIN + endpoint);
  for (const [key, value] of Object.entries({
    service: "WMS", request: "GetMap", version: "1.1.1", layers: definition.layer,
    styles: definition.style, format: definition.format, transparent: String(definition.transparent),
    srs: "EPSG:3857", bbox: resource.bbox, width: String(resource.width), height: String(resource.height),
    time: satelliteIso(resource.compactTime),
  })) url.searchParams.set(key, value);
  return url.toString();
}

function validImageBytes(bytes, mime) {
  if (mime === "image/jpeg") return bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
  return mime === "image/png" && bytes.length >= 8 && bytes[0] === 0x89 && bytes[1] === 0x50
    && bytes[2] === 0x4e && bytes[3] === 0x47 && bytes[4] === 0x0d && bytes[5] === 0x0a
    && bytes[6] === 0x1a && bytes[7] === 0x0a;
}

async function mapConcurrent(items, concurrency, callback) {
  const output = new Array(items.length);
  let cursor = 0;
  const workers = Array.from({ length: Math.min(concurrency, items.length) }, async () => {
    while (cursor < items.length) {
      const index = cursor++;
      output[index] = await callback(items[index]);
    }
  });
  await Promise.all(workers);
  return output;
}

function decodeSatellitePack(buffer) {
  const bytes = new Uint8Array(buffer);
  if (bytes.length < 8 || bytes[0] !== 0x53 || bytes[1] !== 0x4d || bytes[2] !== 0x50 || bytes[3] !== 0x4b) {
    throw new Error("Invalid satellite pack magic");
  }
  const headerLength = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(4, false);
  if (headerLength < 2 || headerLength > bytes.length - 8) throw new Error("Invalid satellite pack index length");
  const header = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + headerLength)));
  if (header.version !== 1 || !Array.isArray(header.records)) throw new Error("Unsupported satellite pack index");
  const payload = bytes.subarray(8 + headerLength);
  for (const record of header.records) {
    if (typeof record.product !== "string" || !/^[a-z0-9-]+$/.test(record.product) || !/^20\d{6}T\d{4}Z$/.test(record.compactTime)
      || !Number.isSafeInteger(record.offset) || !Number.isSafeInteger(record.length)
      || record.offset < 0 || record.length < 1 || record.offset + record.length > payload.length
      || !["image/png", "image/jpeg"].includes(record.mime)) throw new Error("Invalid satellite pack record");
  }
  return { records: header.records, payload };
}

function encodeSatellitePack(records) {
  const unique = new Map();
  for (const record of records) unique.set(`${record.product}@${record.compactTime}`, record);
  const values = [...unique.values()];
  const payloadLength = values.reduce((sum, record) => sum + record.bytes.byteLength, 0);
  const indexed = [];
  let offset = 0;
  for (const record of values) {
    const { bytes, ...metadata } = record;
    indexed.push({ ...metadata, offset, length: bytes.byteLength });
    offset += bytes.byteLength;
  }
  const header = new TextEncoder().encode(JSON.stringify({ version: 1, records: indexed }));
  const output = new Uint8Array(8 + header.byteLength + payloadLength);
  output.set([0x53, 0x4d, 0x50, 0x4b], 0);
  new DataView(output.buffer).setUint32(4, header.byteLength, false);
  output.set(header, 8);
  let cursor = 8 + header.byteLength;
  for (const record of values) { output.set(record.bytes, cursor); cursor += record.bytes.byteLength; }
  return output;
}

function mergeSatellitePack(priorRecords, incomingRecords, priorPayload = new Uint8Array()) {
  const records = new Map();
  for (const record of priorRecords) {
    if (!SATELLITE_FORMATS[record.product]) continue;
    records.set(`${record.product}@${record.compactTime}`, {
      ...record, bytes: priorPayload.slice(record.offset, record.offset + record.length),
    });
  }
  for (const record of incomingRecords) {
    if (SATELLITE_FORMATS[record.product]) records.set(`${record.product}@${record.compactTime}`, record);
  }
  return [...records.values()];
}

function satelliteLayerTimes(xml, layerName, now = Date.now()) {
  const nameToken = "<Name>" + layerName + "</Name>";
  const nameAt = xml.indexOf(nameToken);
  if (nameAt < 0) return [];
  // WMS capabilities commonly put the time dimension on a parent Layer.
  // Walk the layer ancestry from the nearest enclosing Layer outwards, using
  // only direct layer metadata at each level so sibling products cannot leak
  // their dimensions into this product.
  let cursor = nameAt;
  let closedLayers = 0;
  let raw;
  while (cursor > 0) {
    const open = xml.lastIndexOf("<Layer", cursor);
    const close = xml.lastIndexOf("</Layer>", cursor);
    if (close > open) {
      closedLayers++;
      cursor = close - 1;
      continue;
    }
    if (open < 0) break;
    if (closedLayers > 0) {
      closedLayers--;
      cursor = open - 1;
      continue;
    }
    const directClose = xml.indexOf("</Layer>", open);
    const firstChild = xml.indexOf("<Layer", open + 6);
    if (directClose < 0) break;
    const directEnd = firstChild >= 0 && firstChild < directClose ? firstChild : directClose;
    const layer = xml.slice(open, directEnd);
    const dimensions = [...layer.matchAll(/<(?:Dimension|Extent)\b[^>]*name=["']time["'][^>]*>([\s\S]*?)<\/(?:Dimension|Extent)>/gi)];
    raw = dimensions.at(-1)?.[1]?.replace(/&amp;/g, "&").trim();
    if (raw) break;
    cursor = open - 1;
  }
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

let activeSatelliteCapture = null;

function captureSatelliteFrames(env, now = Date.now()) {
  // Avoid duplicate fetches and writes if two cron events reach the same
  // Worker isolate while a capture is still running.
  if (activeSatelliteCapture) return activeSatelliteCapture;
  const task = captureSatelliteFramesOnce(env, now);
  activeSatelliteCapture = task.finally(() => {
    if (activeSatelliteCapture === trackedTask) activeSatelliteCapture = null;
  });
  const trackedTask = activeSatelliteCapture;
  return trackedTask;
}

async function captureSatelliteFramesOnce(env, now) {
  if (!env.SATELLITE_FRAMES) throw new Error("SATELLITE_FRAMES KV binding missing");
  const capsResponse = await fetch("https://view.eumetsat.int/geoserver/ows?service=WMS&request=GetCapabilities&version=1.3.0", {
    cf: { cacheTtl: 300, cacheEverything: true },
  });
  if (!capsResponse.ok) throw new Error("EUMETView capabilities HTTP " + capsResponse.status);
  const xml = await capsResponse.text();
  const packageListing = await listSatelliteKeys(env.SATELLITE_FRAMES, SATELLITE_PACK_PREFIX);
  const legacyListing = await listSatelliteKeys(env.SATELLITE_FRAMES, SATELLITE_LEGACY_PREFIX);
  const entries = packageListing.entries;
  const legacyEntries = legacyListing.entries;
  const existing = new Map(entries.filter((item) => item.name.startsWith(SATELLITE_PACK_PREFIX) && item.name.endsWith(".smpk"))
    .map((item) => [item.name, item]));
  const today = new Date(now).toISOString().slice(0, 10).replace(/-/g, "");
  const usageKey = SATELLITE_PACK_PREFIX + "usage/" + today;
  // KV list returns key metadata, avoiding a separate read for this counter.
  const listedUsage = entries.find((item) => item.name === usageKey)?.metadata;
  let usageState = listedUsage;
  let usageFallbackReads = 0;
  if (!usageState || !Number.isSafeInteger(Number(usageState.packageWrites))) {
    usageFallbackReads++;
    usageState = await env.SATELLITE_FRAMES.get(usageKey, { type: "json" }) ?? null;
  }
  const utcDayStart = Date.parse(`${today.slice(0, 4)}-${today.slice(4, 6)}-${today.slice(6, 8)}T00:00:00Z`);
  const elapsedCronSlots = Math.min(288, Math.floor(Math.max(0, now - utcDayStart) / SATELLITE_CRON_INTERVAL_MS));
  const dailyPackageWrites = Number(usageState?.day === today ? usageState.packageWrites : 0);
  // Older versions wrote one counter at every five-minute invocation. If
  // their metadata has no counterWrites field, conservatively account for all
  // scheduled slots elapsed today during this one-time transition.
  const dailyCounterWrites = usageState?.day === today && Number.isSafeInteger(Number(usageState.counterWrites))
    ? Number(usageState.counterWrites)
    : usageState?.day === today ? elapsedCronSlots : 0;
  const dailyLegacyTtlWrites = Number(usageState?.day === today ? usageState.legacyTtlWrites ?? 0 : 0);
  let dailyWriteOperations = dailyPackageWrites + dailyCounterWrites + dailyLegacyTtlWrites;
  const catalogs = new Map();
  const productsAtTime = new Map();
  for (const [product, definition] of Object.entries(SATELLITE_FORMATS)) {
    const times = satelliteLayerTimes(xml, definition.layer, now);
    catalogs.set(product, new Set(times.map(satelliteCompactTime)));
    for (const stamp of times.map(satelliteCompactTime)) {
      const products = productsAtTime.get(stamp) ?? [];
      products.push(product);
      productsAtTime.set(stamp, products);
    }
  }

  const candidates = [...productsAtTime.keys()].sort((a, b) => Date.parse(satelliteIso(b)) - Date.parse(satelliteIso(a)));
  const plans = [];
  let plannedSubrequests = 1 + packageListing.requests + legacyListing.requests + usageFallbackReads + SATELLITE_SUBREQUEST_HEADROOM;
  // Reserve one KV write for the daily usage record whenever this invocation
  // archives at least one package.
  let packageWriteCapacity = Math.max(0, SATELLITE_CAPTURE_WRITE_LIMIT - dailyWriteOperations - 1);
  for (const compactTime of candidates) {
    const slot = { compactTime, regions: [] };
    let slotSubrequests = 0;
    for (const regionKey of Object.keys(SATELLITE_REGIONS)) {
      const key = satellitePackageKey(regionKey, compactTime);
      const prior = existing.get(key);
      const priorProducts = new Set(prior?.metadata?.products ?? []);
      const missing = (productsAtTime.get(compactTime) ?? []).filter((product) => !priorProducts.has(`${product}@${compactTime}`));
      if (missing.length) {
        slot.regions.push({ compactTime, regionKey, key, prior, missing });
        slotSubrequests += missing.length;
      }
    }
    // Include GetMap calls, prior-pack reads, package writes, and the one
    // quota-counter write in the Workers Free 50-subrequest cap.
    if (!slot.regions.length) continue;
    const regionKvOperations = slot.regions.reduce((sum, region) => sum + 1 + (region.prior ? 1 : 0), 0);
    const quotaCounterOperation = plans.length === 0 ? 1 : 0;
    if (plannedSubrequests + slotSubrequests + regionKvOperations + quotaCounterOperation > SATELLITE_MAX_CAPTURE_SUBREQUESTS) break;
    if (slot.regions.length > packageWriteCapacity) break;
    plans.push(slot);
    plannedSubrequests += slotSubrequests + regionKvOperations + quotaCounterOperation;
    packageWriteCapacity -= slot.regions.length;
  }

  const requested = [];
  for (const slot of plans) for (const region of slot.regions) for (const product of region.missing) {
    requested.push({ slot, region, product, definition: SATELLITE_FORMATS[product] });
  }
  let skipped = 0;
  const results = await mapConcurrent(requested, 6, async (job) => {
    try {
      const response = await fetch(satellitePackSourceUrl(job.product, job.region.regionKey, job.slot.compactTime), { cf: { cacheTtl: 0 } });
      if (!response.ok) return { ...job, error: true };
      const contentType = (response.headers.get("Content-Type") ?? "").split(";")[0].toLowerCase();
      if (contentType !== job.definition.format) return { ...job, error: true };
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (!validImageBytes(bytes, contentType) || bytes.length > SATELLITE_MAX_VALUE_BYTES) return { ...job, error: true };
      const request = satelliteRegionRequest(SATELLITE_REGIONS[job.region.regionKey]);
      return { ...job, record: { product: job.product, compactTime: job.slot.compactTime, mime: contentType,
        layer: job.definition.layer, style: job.definition.style, width: request.width, height: request.height,
        projection: "EPSG:3857", bounds: SATELLITE_REGIONS[job.region.regionKey].bounds, bytes } };
    } catch { return { ...job, error: true }; }
  });
  skipped += results.filter((item) => item.error).length;

  let storedBytes = [...entries, ...legacyEntries].reduce((sum, item) => sum + Number(item.metadata?.bytes ?? 0), 0);
  let projectedStoredBytes = storedBytes;
  let priorReadOperations = 0;
  const writePlans = [];
  for (const region of requested.map((item) => item.region).filter((item, index, list) => list.findIndex((other) => other.key === item.key) === index)) {
    const records = results.filter((item) => item.region.key === region.key && item.record).map((item) => item.record);
    if (!records.length) continue;
    if (region.prior) priorReadOperations++;
    const priorBytes = region.prior ? await env.SATELLITE_FRAMES.get(region.key, { type: "arrayBuffer" }) : null;
    const priorPack = priorBytes ? decodeSatellitePack(priorBytes) : { records: [], payload: new Uint8Array() };
    const merged = mergeSatellitePack(priorPack.records, records, priorPack.payload);
    const packed = encodeSatellitePack(merged);
    if (packed.byteLength > SATELLITE_MAX_VALUE_BYTES || projectedStoredBytes - Number(region.prior?.metadata?.bytes ?? 0) + packed.byteLength > SATELLITE_STORAGE_GUARD_BYTES) {
      skipped += records.length;
      continue;
    }
    const writesByDay = { ...(region.prior?.metadata?.writesByDay ?? {}), [today]: Number(region.prior?.metadata?.writesByDay?.[today] ?? 0) + 1 };
    const regionDef = SATELLITE_REGIONS[region.regionKey];
    writePlans.push({ region, records, packed, metadata: { bytes: packed.byteLength,
      time: satelliteIso(region.compactTime), region: region.regionKey, bounds: regionDef.bounds,
      projection: "EPSG:3857", products: merged.map((item) => `${item.product}@${item.compactTime}`), writesByDay } });
    projectedStoredBytes += packed.byteLength - Number(region.prior?.metadata?.bytes ?? 0);
  }

  const reservedPackageWrites = writePlans.length;
  const legacyCandidate = legacyEntries.find((item) => item.expiration === undefined || item.expiration === null);
  let legacyTtlPlan = null;
  const captureSubrequestBase = 1 + packageListing.requests + legacyListing.requests + usageFallbackReads;
  const legacyReadOperations = legacyCandidate && dailyWriteOperations + reservedPackageWrites + 2 <= SATELLITE_CAPTURE_WRITE_LIMIT
    && captureSubrequestBase + requested.length + priorReadOperations + reservedPackageWrites
      + (reservedPackageWrites > 0 || legacyCandidate ? 1 : 0) + 2 <= SATELLITE_MAX_CAPTURE_SUBREQUESTS - SATELLITE_SUBREQUEST_HEADROOM ? 1 : 0;
  if (legacyReadOperations) {
    try {
      const value = await env.SATELLITE_FRAMES.get(legacyCandidate.name, { type: "arrayBuffer" });
      if (value) legacyTtlPlan = { key: legacyCandidate.name, value, metadata: legacyCandidate.metadata,
        expirationTtl: satelliteLegacyTtlSeconds(legacyCandidate.name, now) };
    } catch (error) {
      console.error("Legacy satellite KV read failed:", error?.message ?? error);
    }
  }
  const reservedLegacyTtlWrites = legacyTtlPlan ? 1 : 0;
  const usageCounterWriteAttempts = reservedPackageWrites > 0 || reservedLegacyTtlWrites > 0 ? 1 : 0;
  let quotaCounterError = false;
  if (usageCounterWriteAttempts > 0) {
    // Reserve the complete batch before any KV writes. If a KV write later
    // fails, the daily budget remains conservatively charged for that attempt.
    const nextPackageWrites = dailyPackageWrites + reservedPackageWrites;
    const nextLegacyTtlWrites = dailyLegacyTtlWrites + reservedLegacyTtlWrites;
    const nextCounterWrites = dailyCounterWrites + usageCounterWriteAttempts;
    const nextUsage = { day: today, packageWrites: nextPackageWrites, counterWrites: nextCounterWrites,
      legacyTtlWrites: nextLegacyTtlWrites };
    try {
      await env.SATELLITE_FRAMES.put(usageKey, JSON.stringify(nextUsage), {
        expirationTtl: 48 * 60 * 60, metadata: nextUsage,
      });
    } catch (error) {
      quotaCounterError = true;
      console.error("Satellite KV quota counter update failed:", error?.message ?? error);
      return { stored: 0, skipped: skipped + reservedPackageWrites, availableTimes: candidates.length,
        attemptedSubrequests: captureSubrequestBase + requested.length + priorReadOperations + legacyReadOperations + usageCounterWriteAttempts, storedBytes,
        dailyPackageWrites, dailyCounterWrites: dailyCounterWrites + 1, dailyTotalWritesEstimate: dailyWriteOperations + 1,
        dailyLegacyTtlWrites,
        quotaCounterError, expiresAfterHours: SATELLITE_RETENTION_TTL_SECONDS / 3600 };
    }
  }

  let stored = 0;
  let packageWriteAttempts = 0;
  for (const plan of writePlans) {
    packageWriteAttempts++;
    try {
      await env.SATELLITE_FRAMES.put(plan.region.key, plan.packed, { expirationTtl: SATELLITE_RETENTION_TTL_SECONDS,
        metadata: plan.metadata });
      storedBytes += plan.packed.byteLength - Number(plan.region.prior?.metadata?.bytes ?? 0);
      stored++;
    } catch (error) {
      skipped += plan.records.length;
      console.error("Satellite KV package write failed:", error?.message ?? error);
      break;
    }
  }
  let legacyTtlWriteAttempts = 0;
  if (legacyTtlPlan) {
    legacyTtlWriteAttempts++;
    try {
      await env.SATELLITE_FRAMES.put(legacyTtlPlan.key, legacyTtlPlan.value, {
        expirationTtl: legacyTtlPlan.expirationTtl, ...(legacyTtlPlan.metadata ? { metadata: legacyTtlPlan.metadata } : {}),
      });
    } catch (error) {
      console.error("Legacy satellite KV TTL update failed:", error?.message ?? error);
    }
  }
  dailyWriteOperations += reservedPackageWrites + reservedLegacyTtlWrites + usageCounterWriteAttempts;
  return { stored, skipped, availableTimes: candidates.length,
    attemptedSubrequests: captureSubrequestBase + requested.length + priorReadOperations + legacyReadOperations
      + usageCounterWriteAttempts + packageWriteAttempts + legacyTtlWriteAttempts,
    storedBytes, dailyPackageWrites: dailyPackageWrites + reservedPackageWrites,
    dailyCounterWrites: dailyCounterWrites + usageCounterWriteAttempts,
    dailyLegacyTtlWrites: dailyLegacyTtlWrites + reservedLegacyTtlWrites,
    dailyTotalWritesEstimate: dailyWriteOperations,
    quotaCounterError, expiresAfterHours: SATELLITE_RETENTION_TTL_SECONDS / 3600 };
}

async function satelliteFrameResponse(request, env, resource, origin) {
  const product = resource.product ?? resource.layer;
  const key = satellitePackageKey(resource.region, resource.compactTime);
  try {
    const pack = await env.SATELLITE_FRAMES?.get(key, { type: "arrayBuffer" });
    if (pack) {
      const decoded = decodeSatellitePack(pack);
      const item = decoded.records.find((record) => record.product === product && record.compactTime === resource.compactTime);
      if (item) {
        const bytes = decoded.payload.slice(item.offset, item.offset + item.length);
      const headers = corsHeaders(origin);
        headers.set("Content-Type", item.mime);
        headers.set("Content-Length", String(bytes.byteLength));
        headers.set("Cache-Control", "public, max-age=3600, immutable");
        headers.set("X-Satellite-Cache", "HIT");
        headers.set("X-Satellite-Source", "kv");
        headers.set("X-Satellite-Frame", resource.compactTime);
        headers.set("X-Satellite-Product", product);
        return new Response(request.method === "HEAD" ? null : bytes, { status: 200, headers });
      }
    }
  } catch { /* KV/free-tier hiccup falls through to the source image. */ }
  // Keep cache misses on the Worker. A redirect would send browsers directly
  // to the WMS and make an archived product appear to bypass Cloudflare.
  try {
    const upstream = await fetch(satellitePackSourceUrl(product, resource.region, resource.compactTime), {
      method: request.method,
      cf: { cacheTtl: 0 },
    });
    const expectedType = SATELLITE_FORMATS[product].format;
    const contentType = (upstream.headers.get("Content-Type") ?? "").split(";")[0].toLowerCase();
    if (!upstream.ok || contentType !== expectedType) {
      await upstream.body?.cancel();
      return response(502, "Satellite source unavailable", origin, {
        "Cache-Control": "no-store", "X-Satellite-Cache": "MISS", "X-Satellite-Source": "eumetsat-error",
        "X-Satellite-Frame": resource.compactTime, "X-Satellite-Product": product,
      });
    }
    const headers = corsHeaders(origin);
    headers.set("Content-Type", contentType);
    const contentLength = upstream.headers.get("Content-Length");
    if (contentLength) headers.set("Content-Length", contentLength);
    headers.set("Cache-Control", "no-store");
    headers.set("X-Satellite-Cache", "MISS");
    headers.set("X-Satellite-Source", "eumetsat-fallback");
    headers.set("X-Satellite-Frame", resource.compactTime);
    headers.set("X-Satellite-Product", product);
    return new Response(request.method === "HEAD" ? null : upstream.body, { status: 200, headers });
  } catch {
    return response(502, "Satellite source unavailable", origin, {
      "Cache-Control": "no-store", "X-Satellite-Cache": "MISS", "X-Satellite-Source": "eumetsat-error",
      "X-Satellite-Frame": resource.compactTime, "X-Satellite-Product": product,
    });
  }
}

async function satelliteStatusResponse(env, origin) {
  const [packages, legacy] = await Promise.all([
    listSatelliteKeys(env.SATELLITE_FRAMES, SATELLITE_PACK_PREFIX),
    listSatelliteKeys(env.SATELLITE_FRAMES, SATELLITE_LEGACY_PREFIX),
  ]);
  const entries = packages.entries.filter((item) => item.name.endsWith(".smpk"));
  const framesByRegion = { overview: 0, sardegna: 0 };
  const productsByRegion = { overview: {}, sardegna: {} };
  const stamps = [];
  let storageBytes = 0;
  for (const entry of entries) {
    const match = entry.name.match(/^sat\/v2\/(overview|sardegna)\/(20\d{6}T\d{4}Z)\.smpk$/);
    if (!match) continue;
    const [, region, stamp] = match;
    framesByRegion[region]++;
    stamps.push(stamp);
    storageBytes += Number(entry.metadata?.bytes ?? 0);
    for (const item of entry.metadata?.products ?? []) {
      const product = String(item).split("@")[0];
      if (SATELLITE_FORMATS[product]) productsByRegion[region][product] = (productsByRegion[region][product] ?? 0) + 1;
    }
  }
  for (const item of legacy.entries) storageBytes += Number(item.metadata?.bytes ?? 0);
  const today = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  const usageKey = SATELLITE_PACK_PREFIX + "usage/" + today;
  const usage = packages.entries.find((item) => item.name === usageKey)?.metadata
    ?? await env.SATELLITE_FRAMES.get(usageKey, { type: "json" }) ?? null;
  const compactIso = (stamp) => stamp
    ? stamp.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})Z$/, "$1-$2-$3T$4:$5:00Z")
    : null;
  const sortedStamps = stamps.sort();
  const body = {
    generatedAt: new Date().toISOString(),
    schedule: "*/5 * * * * UTC",
    retentionHours: SATELLITE_RETENTION_TTL_SECONDS / 3600,
    products: Object.keys(SATELLITE_FORMATS),
    packages: entries.length,
    framesByRegion,
    productsByRegion,
    earliestFrameAt: compactIso(sortedStamps[0]),
    latestFrameAt: compactIso(sortedStamps.at(-1)),
    storageBytesEstimate: storageBytes,
    storageGuardBytes: SATELLITE_STORAGE_GUARD_BYTES,
    dailyWrites: {
      packageWrites: Number(usage?.packageWrites ?? 0),
      counterWrites: Number(usage?.counterWrites ?? 0),
      legacyTtlWrites: Number(usage?.legacyTtlWrites ?? 0),
      estimate: Number(usage?.packageWrites ?? 0) + Number(usage?.counterWrites ?? 0) + Number(usage?.legacyTtlWrites ?? 0),
      budget: SATELLITE_CAPTURE_WRITE_LIMIT,
      freeLimit: 1000,
    },
    legacyKeys: legacy.entries.length,
    diagnosticListOperations: packages.requests + legacy.requests,
  };
  return response(200, JSON.stringify(body), origin, {
    "Content-Type": "application/json; charset=utf-8", "Cache-Control": "public, max-age=30",
  });
}

async function satelliteManifestResponse(env, origin) {
  try {
    const cache = globalThis.caches?.default;
    const cacheKey = new Request("https://sardegna-meteolive-arome.matteotidili.workers.dev/__internal/satellite-manifest-v1");
    if (cache) {
      const cached = await cache.match(cacheKey);
      if (cached) return response(200, await cached.text(), origin, {
        "Content-Type": "application/json; charset=utf-8", "Cache-Control": "public, max-age=30",
        "X-Satellite-Manifest-Source": "edge-cache",
      });
    }
    const listing = await listSatelliteKeys(env.SATELLITE_FRAMES, SATELLITE_PACK_PREFIX);
    // KV retains satellite packages for four hours. Keep the manifest window
    // aligned with that archive so a temporary capture/source outage does not
    // make still-readable frames disappear from the UI after three hours.
    const now = Date.now();
    const cutoff = now - SATELLITE_RETENTION_TTL_SECONDS * 1000;
    const framesByRegion = { overview: new Map(), sardegna: new Map() };
    for (const entry of listing.entries) {
      const match = entry.name.match(/^sat\/v2\/(overview|sardegna)\/(20\d{6}T\d{4}Z)\.smpk$/);
      if (!match) continue;
      const [, region, stamp] = match;
      const at = Date.parse(satelliteIso(stamp));
      if (!Number.isFinite(at) || at < cutoff || at > now) continue;
      for (const record of entry.metadata?.products ?? []) {
        const [product, recordStamp] = String(record).split("@");
        if (recordStamp !== stamp || !SATELLITE_FORMATS[product]) continue;
        const times = framesByRegion[region].get(product) ?? new Set();
        times.add(stamp);
        framesByRegion[region].set(product, times);
      }
    }
    const overviewBounds = SATELLITE_REGIONS.overview.bounds;
    const products = Object.entries(SATELLITE_FORMATS).map(([product, definition]) => {
      const overview = framesByRegion.overview.get(product) ?? new Set();
      const sardegna = framesByRegion.sardegna.get(product) ?? new Set();
      const stamps = [...overview].filter((stamp) => sardegna.has(stamp)).sort();
      const frames = stamps.map(satelliteIso);
      const latest = frames.at(-1) ?? null;
      const wms_url = `https://view.eumetsat.int/geoserver${definition.endpoint === "wms" ? "/wms" : `/${definition.endpoint}/ows`}`;
      return {
        product, label: definition.label, layer: definition.layer, attribution: definition.attribution,
        format: definition.format, step_minutes: definition.step_minutes, wms_url,
        bounds: overviewBounds, frames, latest, latestAgeMinutes: latest ? Math.max(0, Math.floor((now - Date.parse(latest)) / 60_000)) : null,
        daytime_only: definition.daytime_only,
        ...(definition.visibleLayer ? { sandwich_visible: {
          wms_url: "https://view.eumetsat.int/geoserver/wms", layer: definition.visibleLayer, format: "image/jpeg",
        } } : {}),
      };
    });
    const body = JSON.stringify({ generatedAt: new Date(now).toISOString(), archiveWindowHours: SATELLITE_RETENTION_TTL_SECONDS / 3600,
      source: "sat/v2", regions: Object.keys(SATELLITE_REGIONS), listOperations: listing.requests, products });
    const result = response(200, body, origin, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "public, max-age=30",
      "X-Satellite-Manifest-Source": "kv-metadata" });
    if (cache) await cache.put(cacheKey, result.clone()).catch(() => {});
    return result;
  } catch (error) {
    console.error("Satellite manifest read failed:", error?.message ?? String(error));
    return response(503, JSON.stringify({ error: "Satellite archive manifest unavailable" }), origin, {
      "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store",
    });
  }
}

async function satelliteDetailResponse(request, resource, origin) {
  try {
    const upstream = await fetch(satelliteDetailSourceUrl(resource), {
      method: request.method,
      cf: { cacheTtl: 60, cacheEverything: true },
    });
    const expectedType = SATELLITE_FORMATS[resource.product].format;
    const contentType = (upstream.headers.get("Content-Type") ?? "").split(";")[0].toLowerCase();
    if (!upstream.ok || contentType !== expectedType) {
      await upstream.body?.cancel();
      return response(502, "Satellite detail unavailable", origin, { "Cache-Control": "no-store",
        "X-Satellite-Cache": "MISS", "X-Satellite-Source": "eumetsat-error",
        "X-Satellite-Frame": resource.compactTime, "X-Satellite-Product": resource.product });
    }
    const headers = corsHeaders(origin);
    headers.set("Content-Type", contentType);
    const contentLength = upstream.headers.get("Content-Length");
    if (contentLength) headers.set("Content-Length", contentLength);
    headers.set("Cache-Control", "public, max-age=60");
    headers.set("X-Satellite-Cache", "MISS");
    headers.set("X-Satellite-Source", "eumetsat-detail");
    headers.set("X-Satellite-Frame", resource.compactTime);
    headers.set("X-Satellite-Product", resource.product);
    return new Response(request.method === "HEAD" ? null : upstream.body, { status: 200, headers });
  } catch {
    return response(502, "Satellite detail unavailable", origin, { "Cache-Control": "no-store",
      "X-Satellite-Cache": "MISS", "X-Satellite-Source": "eumetsat-error",
      "X-Satellite-Frame": resource.compactTime, "X-Satellite-Product": resource.product });
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(captureSatelliteFrames(env).then((result) => {
      console.log("Satellite archive capture", JSON.stringify({
        cron: event.cron, scheduledAt: new Date(event.scheduledTime ?? Date.now()).toISOString(), ...result,
      }));
    }).catch((error) => console.error("Satellite archive update failed:", JSON.stringify({
      cron: event.cron, scheduledAt: new Date(event.scheduledTime ?? Date.now()).toISOString(), message: error?.message ?? String(error),
    }))));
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
    if (url.pathname === "/satellite-manifest") {
      if (!env.SATELLITE_FRAMES) return response(503, "Satellite archive unavailable", origin, { "Cache-Control": "no-store" });
      return satelliteManifestResponse(env, origin);
    }
    if (url.pathname === "/satellite-status") {
      if (!env.SATELLITE_FRAMES) return response(503, "Satellite archive unavailable", origin, { "Cache-Control": "no-store" });
      try { return await satelliteStatusResponse(env, origin); }
      catch { return response(503, "Satellite archive status unavailable", origin, { "Cache-Control": "no-store" }); }
    }
    const satelliteDetail = satelliteDetailPathParts(url);
    if (url.pathname.startsWith("/satellite-detail/")) {
      if (!satelliteDetail) return response(400, "Invalid satellite detail request", origin, { "Cache-Control": "no-store" });
      return satelliteDetailResponse(request, satelliteDetail, origin);
    }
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

export { pathParts, rangeAllowed, satellitePathParts, satelliteLayerTimes, satelliteSourceUrl,
  satellitePackSourceUrl, satellitePackageKey, satelliteDetailPathParts, satelliteDetailSourceUrl,
  encodeSatellitePack, decodeSatellitePack, captureSatelliteFrames, satelliteManifestResponse };
