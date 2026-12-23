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

// The edge keeps immutable indexes and exact byte intervals, never whole packs.
// Cache API stores a range as its own 200 object. Restore its original 206
// and Content-Range before adding the CORS headers for this particular caller.
async function numericAsset(resource, request, ctx) {
  const cache = globalThis.caches?.default;
  const range = request.headers.get("Range");
  const bounded = range && resource.filename.endsWith(".pack");
  const index = !range && resource.filename.endsWith(".index.json");
  const load = () => fetchReleaseAsset(resource.tag, resource.filename, request);
  if (!cache || request.method !== "GET" || request.headers.has("If-Range") || !(bounded || index)) {
    return load();
  }
  const key = new Request(new URL(request.url).origin + "/__internal/numeric-v1/" +
    resource.tag + "/" + resource.filename + "/" + (range || "index"));
  const hit = await cache.match(key).catch(() => null);
  const marker = "X-Archive-Byte-Range";
  if (hit && hit.status === 200 && (index || hit.headers.has(marker))) {
    const headers = new Headers(hit.headers);
    if (bounded) headers.set("Content-Range", headers.get(marker));
    headers.delete(marker);
    headers.set("X-Numeric-Cache", "HIT");
    return new Response(hit.body, { status: index ? 200 : 206, headers });
  }
  const asset = await load();
  if (asset.status !== (index ? 200 : 206)) return asset;
  const copy = asset.clone();
  const headers = new Headers(copy.headers);
  if (bounded) {
    headers.set(marker, headers.get("Content-Range"));
    headers.delete("Content-Range");
  }
  const store = cache.put(key, new Response(copy.body, { headers })).catch(() => {});
  if (ctx?.waitUntil) ctx.waitUntil(store);
  else await store;
  asset.headers.set("X-Numeric-Cache", "MISS");
  return asset;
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
const SATELLITE_MAX_VALUE_BYTES = 25 * 1024 * 1024;
// Cloudflare KV Free includes 1 GB of namespace storage. Leave at least 30%
// unused even if the quota is interpreted as decimal gigabytes.
const SATELLITE_STORAGE_GUARD_BYTES = 650 * 1024 * 1024;
// Soft target 600/day. Keep a reserve even when late products arrive in several batches.
const SATELLITE_CAPTURE_WRITE_LIMIT = 800;
const SATELLITE_RETENTION_TTL_SECONDS = 4 * 60 * 60;
const SATELLITE_CRON_INTERVAL_MS = 5 * 60 * 1000;
const SATELLITE_FORMATS = {
  "ir105": { layer: "mtg_fd:ir105_hrfi", endpoint: "mtg_fd/ir105_hrfi", label: "MTG Infrarosso HD", attribution: "© EUMETSAT · MTG FCI HRFI IR10.5 µm", format: "image/jpeg", step_minutes: 10, daytime_only: false, transparent: false, style: "" },
  "vis06": { layer: "mtg_fd:vis06_hrfi", endpoint: "mtg_fd/vis06_hrfi", label: "MTG Visibile HD", attribution: "© EUMETSAT · MTG FCI HRFI VIS0.6 µm", format: "image/jpeg", step_minutes: 10, daytime_only: true, transparent: false, style: "" },
  "sandwich": { layer: "mtg_fd:ir105_hrfi", endpoint: "wms", label: "MTG Sandwich · VIS 0,6 µm + IR 10,5 µm", attribution: "© EUMETSAT · MTG FCI HRFI VIS0.6 µm + IR10.5 µm", format: "image/png", step_minutes: 10, daytime_only: false, transparent: true, style: "mtg_fd_ir105_hrfi_style_02", visibleLayer: "mtg_fd:vis06_hrfi" },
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
  const match = url.pathname.match(/^\/satellite-frame\/(ir105|ir105-sandwich|vis06|sandwich|geocolour|cloudtype)\/(overview|sardegna)\/(20\d{6}T\d{4}Z)\.(jpg|png)$/);
  if (!match) return null;
  const layer = match[1] === "ir105-sandwich" ? "sandwich" : match[1];
  const product = layer === "sandwich" ? "sandwich" : layer;
  const definition = SATELLITE_FORMATS[product];
  if (!definition || (definition.format === "image/jpeg" ? match[4] !== "jpg" : match[4] !== "png")) return null;
  return { layer: product, region: match[2], compactTime: match[3] };
}

function satelliteDetailPathParts(url, now = Date.now()) {
  const match = url.pathname.match(/^\/satellite-detail\/(ir105|vis06|sandwich|geocolour|cloudtype)\/(20\d{6}T\d{4}Z)\.(jpg|png)$/);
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
  for (const record of records) unique.set(recordId(record), record);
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

const HOUR = 3600000;
const WINDOW = SATELLITE_RETENTION_TTL_SECONDS * 1000;
const stampMs = stamp => Date.parse(satelliteIso(stamp));
const utcDay = ms => new Date(ms).toISOString().slice(0, 10);
const recordId = r => [r.compactTime, r.region, r.product].join("/");
const totals = () => ({cycles:0, lists:0, reads:0, attempts:0, writes:0, errors:0, duplicates:0, imported:0});

function today(state, now) {
  return state.days[utcDay(now)] ??= totals();
}

function livePacks(state, now) {
  return state.packs.filter(p => p.expires > now && stampMs(p.stamp) >= now-WINDOW && stampMs(p.stamp) <= now);
}

// Single SQLite-backed Durable Object. Its storage is independent of Workers KV.
// The single writer journals intent before a put, then publishes only committed keys.
export class SatelliteArchive {
  constructor(ctx, env) {
    this.storage = ctx.storage;
    this.kv = env.SATELLITE_FRAMES;
    this.busy = false;
    // Migrate once on creation so readers retain their timeline across deployment.
    ctx.blockConcurrencyWhile(async () => {
      const state=await this.load();
      if (!state.initialized && !state.directAttempt) {
        try {
          state.bootstrapAfter=0;
          await this.bootstrap(state,{lists:0},Date.now());
        } catch (error) {
          console.error("Migration",error.name);
          await this.importKnown(state, Date.now());
        }
      }
    });
  }

  async load() {
    return await this.storage.get("archive") ?? {
      packs:[], recent:[], days:{}, retry:{}, lastSlot:-1, initialized:false,
    };
  }

  async save(state) {
    await this.storage.put("archive", state);
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (request.method === "POST") {
      const result = await this.run(Number(url.searchParams.get("slot")));
      return Response.json(result);
    }
    const now = Date.now();
    const state = await this.load();
    const packs = livePacks(state, now);
    if (url.pathname === "/frame") {
      const id = url.searchParams.get("id");
      return Response.json({key:packs.find(p => p.ids.includes(id))?.key ?? null});
    }
    return Response.json({packs, recent:state.recent, days:state.days, initialized:state.initialized});
  }

  async run(slot) {
    if (!Number.isSafeInteger(slot)) throw Error("invalid slot");
    if (this.busy) {
      this.overlaps=(this.overlaps||0)+1;
      return {slot, outcome:"overlap", duplicates:1};
    }
    this.busy = true;
    try {
      const now = Date.now();
      const state = await this.load();
      if (slot <= state.lastSlot || now-slot >= SATELLITE_CRON_INTERVAL_MS) {
        today(state,now).duplicates++;
        await this.save(state);
        return {slot, outcome:"duplicate-or-late", duplicates:1};
      }
      state.lastSlot = slot;
      state.packs = state.packs.filter(p => p.expires > now);
      for (const day in state.days) if (day < utcDay(now-4*24*HOUR)) delete state.days[day];
      for (const id in state.retry) if (stampMs(id.split("/")[0]) < now-WINDOW) delete state.retry[id];
      const m = {slot, started:new Date(now).toISOString(), lists:0, reads:0, attempts:0, writes:0,
        acquired:0, unchanged:0, recovered:0, retries:0, errors:0, requested:0, deferred:0};
      today(state, now).cycles++;
      await this.save(state);
      try {
        await this.capture(state, m, now);
        m.outcome = m.errors ? "partial" : "ok";
      } catch (e) {
        m.outcome = "error";
        m.errors++;
        m.reason = e.name === "TimeoutError" ? "timeout" : (m.phase || "archive");
      }
      m.duplicates=this.overlaps||0;
      this.overlaps=0;
      today(state,now).duplicates+=m.duplicates;
      m.durationMs = Date.now()-now;
      today(state, now).errors += m.errors;
      state.recent = [...state.recent.slice(-11),m];
      await this.save(state);
      return m;
    } finally { this.busy = false; }
  }

  async importKnown(state,now) {
    // When LIST is unavailable, inspect the exact 10-minute keys once.
    // Cancel binary streams immediately after their metadata arrives.
    state.directAttempt=true;
    const day=utcDay(now).replaceAll("-","");
    const stats=today(state,now);
    stats.reads++;
    const old=await this.kv.get(SATELLITE_PACK_PREFIX+"usage/"+day,{type:"json"}).catch(()=>null);
    if (old) stats.imported=(old.packageWrites||0)+(old.counterWrites||0)+(old.legacyTtlWrites||0);
    const latest=Math.floor(now/600000)*600000;
    const jobs=[];
    for (let t=latest;t>=now-WINDOW;t-=600000) {
      for (const region of Object.keys(SATELLITE_REGIONS)) jobs.push({region,stamp:satelliteCompactTime(t)});
    }
    await mapConcurrent(jobs,4,async ({region,stamp})=>{
      const key=satellitePackageKey(region,stamp);
      if (state.packs.some(p=>p.key===key)) return;
      stats.reads++;
      try {
        const {metadata,value}=await this.kv.getWithMetadata(key,{type:"stream"});
        await value?.cancel();
        const ids=(metadata?.products||[]).flatMap(item=>{
          const [prod,time]=item.split("@");
          return time===stamp && Object.hasOwn(SATELLITE_FORMATS,prod) ? [stamp+"/"+region+"/"+prod] : [];
        });
        if (ids.length) state.packs.push({key,stamp,ids,bytes:metadata.bytes||0,expires:stampMs(stamp)+WINDOW});
      } catch { stats.errors++; }
    });
    state.initialized=true;
    await this.save(state);
  }

  async bootstrap(state, m, now) {
    // One migration from the old four-hour archive. Only the initial migration and scheduled recovery may enumerate.
    // Retry an unavailable LIST only on the next hour, with a bounded page count.
    if (state.initialized || state.bootstrapAfter > now) return;
    state.bootstrapAfter = now+HOUR;
    await this.save(state);
    const entries = [];
    let cursor;
    do {
      m.lists++;
      today(state,now).lists++;
      const page = await this.kv.list({prefix:"sat/v2/", limit:1000, ...(cursor ? {cursor} : {})});
      entries.push(...page.keys);
      if (page.list_complete !== false) break;
      if (!page.cursor || m.lists >= 2) throw Error("incomplete migration");
      cursor = page.cursor;
    } while (cursor);
    const day = utcDay(now).replaceAll("-","");
    const legacy = entries.find(e => e.name === SATELLITE_PACK_PREFIX+"usage/"+day)?.metadata;
    if (legacy) today(state,now).imported = (legacy.packageWrites||0)+(legacy.counterWrites||0)+(legacy.legacyTtlWrites||0);
    for (const {name:key,metadata:meta,expiration} of entries) {
      if (!meta || state.packs.some(p=>p.key===key)) continue;
      const match = key.match(/^sat\/v2\/(overview|sardegna)\/(20\d{6}T\d{4}Z)\.smpk$/);
      const stamp = match?.[2] ?? meta.stamp;
      if (!stamp || !Number.isFinite(stampMs(stamp))) continue;
      const ids = match ? (meta.products||[]).flatMap(item=>{
        const [product,time]=item.split("@");
        return time===stamp && Object.hasOwn(SATELLITE_FORMATS,product) ? [stamp+"/"+match[1]+"/"+product] : [];
      }) : key.startsWith("sat/v3/") ? meta.ids : [];
      if (ids?.length) state.packs.push({key,stamp,ids,bytes:meta.bytes||0,expires:expiration*1000||stampMs(stamp)+WINDOW});
    }
    state.initialized=true;
    await this.save(state);
  }

  async capture(state, m, now) {
    m.phase="migration";
    await this.bootstrap(state,m,now);
    if (!state.initialized) throw Error("migration pending");
    if (state.pending) {
      // An interrupted put may have succeeded. Confirm it by exact key after propagation.
      m.phase="reconcile";
      const p=state.pending;
      if (now-p.created < 90000) throw Error("awaiting propagation");
      m.reads++;
      today(state,now).reads++;
      const bytes=await this.kv.get(p.key,{type:"arrayBuffer"});
      if (bytes && bytes.byteLength===p.bytes) {
        state.packs.push(p);
        m.recovered++;
      } else if (now-p.created < 8*60000) {
        throw Error("unconfirmed put");
      }
      delete state.pending;
      await this.save(state);
    }
    m.phase="capabilities";
    const caps=await fetch("https://view.eumetsat.int/geoserver/ows?service=WMS&request=GetCapabilities&version=1.3.0",{
      cf:{cacheTtl:240,cacheEverything:true},signal:AbortSignal.timeout(25000),
    });
    if (!caps.ok) throw Error("capabilities unavailable");
    const xml=await caps.text();
    const present=new Set(livePacks(state,now).flatMap(p=>p.ids));
    const slots=new Map();
    m.latestSource={};
    for (const [product,definition] of Object.entries(SATELLITE_FORMATS)) {
      const times=satelliteLayerTimes(xml,definition.layer,now);
      m.latestSource[product]=times[0]??null;
      if (!times.length) m.errors++;
      for (const time of times) {
        if (Date.parse(time)<now-WINDOW) continue;
        const stamp=satelliteCompactTime(time);
        for (const region of Object.keys(SATELLITE_REGIONS)) {
          const job={product,region,compactTime:stamp};
          const id=recordId(job);
          if (present.has(id)) { m.unchanged++; continue; }
          if (state.retry[id]?.after > now) { m.deferred++; continue; }
          if (!slots.has(stamp)) slots.set(stamp,[]);
          slots.get(stamp).push(job);
        }
      }
    }
    if (m.errors===Object.keys(SATELLITE_FORMATS).length) throw Error("invalid catalog");
    // Several products are published at different times. Start slow RGB overviews
    // alongside the other jobs, instead of serializing their network timeouts.
    const queue=[...slots.keys()].sort().reverse();
    const deadline=Math.min(now+245000,m.slot+270000);
    m.failures=[];
    const slow=j=>j.region==="overview" && (j.product==="geocolour" || j.product==="cloudtype");
    while (queue.length) {
      const jobs=[];
      const stamps=[];
      while (queue.length && stamps.length<6-m.attempts) {
        const batch=slots.get(queue[0]);
        if (jobs.length+batch.length>12 || m.requested+jobs.length+batch.length>32) break;
        stamps.push(queue.shift());
        jobs.push(...batch);
      }
      if (!jobs.length || Date.now()>deadline-15000) {
        m.deferred+=jobs.length+queue.reduce((n,t)=>n+slots.get(t).length,0);
        break;
      }
      m.phase="images";
      // Keep at least three connections available for the latest lighter frames.
      const heavy=jobs.filter(slow);
      const ordered=[...heavy.slice(0,2),...jobs.filter(j=>!slow(j)),...heavy.slice(2)];
      const download=async job=>{
        const stamp=job.compactTime;
        const remaining=deadline-Date.now();
        if (remaining<5000) { m.deferred++; return null; }
        const id=recordId(job);
        const def=SATELLITE_FORMATS[job.product];
        const attempts=state.retry[id]?.attempts||0;
        if (attempts) m.retries++;
        m.requested++;
        try {
          const res=await fetch(satellitePackSourceUrl(job.product,job.region,stamp),{
            cf:{cacheTtl:0},signal:AbortSignal.timeout(Math.min(slow(job)?190000:70000,remaining)),
          });
          if (!res.ok || res.headers.get("Content-Type")?.split(";")[0].toLowerCase()!==def.format) {
            await res.body?.cancel();
            throw Error("HTTP "+res.status);
          }
          const bytes=new Uint8Array(await res.arrayBuffer());
          if (!validImageBytes(bytes,def.format) || bytes.length>SATELLITE_MAX_VALUE_BYTES) throw Error("invalid bytes");
          const area=SATELLITE_REGIONS[job.region];
          const {width,height}=satelliteRegionRequest(area);
          delete state.retry[id];
          return {...job,mime:def.format,layer:def.layer,style:def.style,width,height,
            projection:"EPSG:3857",bounds:area.bounds,bytes};
        } catch (error) {
          m.errors++;
          const reason=/^HTTP [0-9]{3}$/.test(error.message) ? error.message : error.name;
          m.failures.push({id,reason});
          state.retry[id]={attempts:attempts+1,after:now+Math.min(4,2**attempts)*SATELLITE_CRON_INTERVAL_MS-30000};
          return null;
        }
      };
      // Publish each completed timestamp immediately. Serialize reservations
      // and confirmations even when other downloads finish during a KV put.
      const pending=new Map(stamps.map(t=>[t,{left:slots.get(t).length,records:[]}]));
      let writes=Promise.resolve(), failure;
      await mapConcurrent(ordered,5,async job=>{
        const image=await download(job);
        const batch=pending.get(job.compactTime);
        if (image) batch.records.push(image);
        if (--batch.left || !batch.records.length) return;
        writes=writes.then(async()=>{
          if (failure) return;
          try { await this.commit(state,m,job.compactTime,batch.records); }
          catch (error) { failure=error; }
        });
      });
      await writes;
      if (failure) throw failure;
    }
    delete m.phase;
  }

  async commit(state,m,stamp,records) {
    m.phase="write";
    const bytes=records.reduce((n,r)=>n+r.bytes.length,0);
    if (bytes+records.length*1024>SATELLITE_MAX_VALUE_BYTES && records.length>1) {
      const mid=Math.ceil(records.length/2);
      await this.commit(state,m,stamp,records.slice(0,mid));
      await this.commit(state,m,stamp,records.slice(mid));
      return;
    }
    const packed=encodeSatellitePack(records);
    const ids=records.map(recordId);
    const created=Date.now();
    const usage=today(state,created);
    if (packed.byteLength>SATELLITE_MAX_VALUE_BYTES ||
        state.packs.reduce((n,p)=>n+p.bytes,0)+packed.byteLength>SATELLITE_STORAGE_GUARD_BYTES ||
        usage.attempts+usage.imported>=SATELLITE_CAPTURE_WRITE_LIMIT || m.attempts>=6) {
      throw Error("budget");
    }
    const suffix=records.map(r=>r.region[0]+"-"+r.product).sort().join("_");
    const key="sat/v3/"+stamp+"/"+suffix+".smpk";
    const meta={ids,stamp,bytes:packed.byteLength};
    state.pending={...meta,key,created,expires:created+WINDOW};
    usage.attempts++;
    m.attempts++;
    await this.save(state);
    await this.kv.put(key,packed,{expirationTtl:SATELLITE_RETENTION_TTL_SECONDS,metadata:meta});
    state.packs.push(state.pending);
    delete state.pending;
    usage.writes++;
    m.writes++;
    m.acquired+=records.length;
    await this.save(state);
  }
}

async function archiveRequest(env,path,method="GET") {
  const ns=env.ARCHIVE;
  const res=await ns.get(ns.idFromName("mtg")).fetch("https://internal"+path,{method});
  if (!res.ok) throw Error("archive unavailable");
  return res.json();
}

function captureSatelliteFrames(env, slot=Date.now()) {
  return archiveRequest(env,"/capture?slot="+slot,"POST");
}

async function satelliteFrameResponse(request, env, resource, origin) {
  const product = resource.product ?? resource.layer;
  const cache=globalThis.caches?.default;
  const cacheKey=new Request(new URL(request.url).origin+"/__internal/mtg-v3/"+recordId({...resource,product}));
  if (cache) {
    const cached=await cache.match(cacheKey).catch(()=>null);
    if (cached) {
      const headers=new Headers(cached.headers);
      corsHeaders(origin).forEach((value,key)=>headers.set(key,value));
      headers.set("X-Satellite-Source","edge");
      return new Response(request.method==="HEAD" ? null : cached.body,{headers});
    }
  }
  try {
    const id=recordId({...resource,product});
    const {key}=await archiveRequest(env,"/frame?id="+encodeURIComponent(id));
    if (!key) throw Error("not indexed");
    const pack = await env.SATELLITE_FRAMES?.get(key, { type: "arrayBuffer" });
    if (pack) {
      const decoded = decodeSatellitePack(pack);
      const item = decoded.records.find((record) => record.product === product && (!record.region || record.region === resource.region) && record.compactTime === resource.compactTime);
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
        const hit = new Response(request.method === "HEAD" ? null : bytes, { status: 200, headers });
        if (cache && request.method==="GET") await cache.put(cacheKey,hit.clone()).catch(()=>{});
        return hit;
      }
    }
  } catch { /* KV/free-tier hiccup falls through to the source image. */ }
  // Keep cache misses on the Worker. A redirect would send browsers directly
  // to the WMS and make an archived product appear to bypass Cloudflare.
  try {
    const upstream = await fetch(satellitePackSourceUrl(product, resource.region, resource.compactTime), {
      method: request.method, signal: AbortSignal.timeout(120000),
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
  const {packs, recent, days, initialized} = await archiveRequest(env,"/index");
  const now=Date.now();
  const todayStats=days[utcDay(now)] ?? totals();
  const frames={overview:new Set(),sardegna:new Set()};
  const productsByRegion={overview:{},sardegna:{}};
  for (const id of new Set(packs.flatMap(p=>p.ids))) {
    const [stamp,region,product]=id.split("/");
    frames[region].add(stamp);
    const counts=productsByRegion[region];
    counts[product]=(counts[product]||0)+1;
  }
  const stamps=packs.map(p=>p.stamp).sort();
  const body={
    generatedAt:new Date(now).toISOString(), schedule:"*/5 * * * * UTC", retentionHours:4,
    products:Object.keys(SATELLITE_FORMATS), packages:packs.length, initialized,
    framesByRegion:{overview:frames.overview.size,sardegna:frames.sardegna.size}, productsByRegion,
    earliestFrameAt:stamps.length ? satelliteIso(stamps[0]) : null,
    latestFrameAt:stamps.length ? satelliteIso(stamps.at(-1)) : null,
    storageBytesEstimate:packs.reduce((n,p)=>n+p.bytes,0), storageGuardBytes:SATELLITE_STORAGE_GUARD_BYTES,
    dailyWrites:{estimate:todayStats.imported+todayStats.attempts, counterWrites:0, budget:SATELLITE_CAPTURE_WRITE_LIMIT, freeLimit:1000},
    diagnosticListOperations:0, scope:"archive cron only, excluding HTTP reads and other account usage",
    utcDays:days, recent
  };
  return response(200,JSON.stringify(body),origin,{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"});
}

async function satelliteManifestResponse(env, origin) {
  try {
    const cache = globalThis.caches?.default;
    const cacheKey = new Request("https://sardegna-meteolive-arome.matteotidili.workers.dev/__internal/satellite-manifest-v3");
    if (cache) {
      const cached = await cache.match(cacheKey).catch(()=>null);
      if (cached) return response(200, await cached.text(), origin, {
        "Content-Type": "application/json; charset=utf-8", "Cache-Control": "public, max-age=30",
        "X-Satellite-Manifest-Source": "edge-cache",
      });
    }
    const {packs,initialized}=await archiveRequest(env,"/index");
    if (!initialized) throw Error("migration pending");
    const now=Date.now();
    const framesByRegion={overview:new Map(),sardegna:new Map()};
    for (const id of packs.flatMap(p=>p.ids)) {
      const [stamp,region,product]=id.split("/");
      if (!Object.hasOwn(SATELLITE_FORMATS,product) || stampMs(stamp)<now-WINDOW || stampMs(stamp)>now) continue;
      const times=framesByRegion[region].get(product) ?? new Set();
      times.add(stamp);
      framesByRegion[region].set(product,times);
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
      source: "sat/v3", regions: Object.keys(SATELLITE_REGIONS), listOperations: 0, products });
    const result = response(200, body, origin, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "public, max-age=30",
      "X-Satellite-Manifest-Source": "archive-index" });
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
      method: request.method, signal: AbortSignal.timeout(120000),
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
    event.noRetry?.();
    ctx.waitUntil(captureSatelliteFrames(env,event.scheduledTime).then(result=>{
      console.log(JSON.stringify({trigger:"cron",cron:event.cron,...result}));
      if (result.outcome==="error") throw Error("Satellite acquisition failed: "+result.reason);
    }));
  },
  async fetch(request, env = {}, ctx) {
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
      const upstream = await numericAsset(resource, request, ctx);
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
