import test from "node:test";
import assert from "node:assert/strict";
import worker, { pathParts, rangeAllowed, satellitePathParts, satellitePackageKey, encodeSatellitePack,
  decodeSatellitePack, satellitePackSourceUrl, satelliteDetailPathParts, satelliteDetailSourceUrl,
  captureSatelliteFrames, satelliteManifestResponse } from "../src/index.js";

const tag = "arome-numeric-20261202T06Z";
const pack = "arome-t2m-20261202T06Z.pack";

test("accepts only matching release assets and known parameters", () => {
  assert.deepEqual(pathParts(new URL(`https://worker.test/numeric/${tag}/${pack}`)), { tag, filename: pack });
  assert.equal(pathParts(new URL(`https://worker.test/numeric/${tag}/arome-unknown-20261202T06Z.pack`)), null);
  assert.equal(pathParts(new URL(`https://worker.test/numeric/${tag}/arome-t2m-20261202T00Z.pack`)), null);
});

test("accepts immutable progressive shard releases and rejects cross-shard asset names", () => {
  const run = "20261203T120000Z";
  const tag = `arome-numeric-${run}-h04-06`;
  const pack = `arome-t2m-${run}-h04-06.pack`;
  assert.deepEqual(pathParts(new URL(`https://worker.test/numeric/${tag}/${pack}`)), { tag, filename: pack });
  assert.deepEqual(pathParts(new URL(`https://worker.test/numeric/arome-numeric-${run}-r2/arome-t2m-${run}.pack`)), {
    tag: `arome-numeric-${run}-r2`, filename: `arome-t2m-${run}.pack`,
  });
  assert.equal(pathParts(new URL(`https://worker.test/numeric/${tag}/arome-t2m-${run}-h01-03.pack`)), null);
});

test("allows bounded single byte ranges only", () => {
  assert.equal(rangeAllowed("bytes=20-99"), true);
  assert.equal(rangeAllowed("bytes=0-2097151"), true);
  assert.equal(rangeAllowed("bytes=0-2097152"), false);
  assert.equal(rangeAllowed("bytes=0-10,20-30"), false);
  assert.equal(rangeAllowed("bytes=-100"), false);
});

test("streams upstream 206 and adds the exact CORS and range headers", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), init });
    if (calls.length === 1) return new Response(null, { status: 302, headers: { Location: "https://release-assets.githubusercontent.com/download/test" } });
    return new Response(new Uint8Array([1, 2, 3]), { status: 206, headers: { "Content-Range": "bytes 0-2/30", "Content-Length": "3" } });
  };
  try {
    const request = new Request(`https://worker.test/numeric/${tag}/${pack}`, {
      headers: { Origin: "https://matteotidili.github.io", Range: "bytes=0-2" },
    });
    const result = await worker.fetch(request);
    assert.equal(result.status, 206);
    assert.equal(result.headers.get("Access-Control-Allow-Origin"), "https://matteotidili.github.io");
    assert.equal(result.headers.get("Access-Control-Expose-Headers").includes("Content-Range"), true);
    assert.equal(result.headers.get("Content-Range"), "bytes 0-2/30");
    assert.equal(calls.length, 2);
    assert.equal(calls[1].init.headers.get("Range"), "bytes=0-2");
    assert.equal(await result.arrayBuffer().then((b) => b.byteLength), 3);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("does not pass through a full 200 response when a range was requested", async () => {
  const originalFetch = globalThis.fetch;
  let call = 0;
  globalThis.fetch = async (input, init) => {
    call++;
    if (call === 1) return new Response(null, { status: 302, headers: { Location: "https://release-assets.githubusercontent.com/download/test" } });
    return new Response(new Uint8Array([9, 8, 7]), { status: 200 });
  };
  try {
    const request = new Request(`https://worker.test/numeric/${tag}/${pack}`, {
      headers: { Origin: "https://matteotidili.github.io", Range: "bytes=0-2" },
    });
    const result = await worker.fetch(request);
    assert.equal(result.status, 502);
    assert.equal(await result.text(), "");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("rejects unrelated origins and generic proxy paths", async () => {
  const other = await worker.fetch(new Request(`https://worker.test/numeric/${tag}/${pack}`, { headers: { Origin: "https://evil.example" } }));
  assert.equal(other.status, 403);
  const generic = await worker.fetch(new Request("https://worker.test/?url=https://example.com"));
  assert.equal(generic.status, 404);
});


test("satellite archive route extracts byte-identical JPEG and transparent PNG frames from a shared pack", async () => {
  const time = "20261205T1620Z";
  const jpg = new Uint8Array([0xff, 0xd8, 0xff, 0x00, 0x01]);
  const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00]);
  const pack = encodeSatellitePack([
    { product: "ir105", compactTime: time, mime: "image/jpeg", bytes: jpg },
    { product: "h40b", compactTime: time, mime: "image/png", bytes: png },
  ]);
  const decoded = decodeSatellitePack(pack);
  assert.equal(decoded.records.length, 2);
  assert.deepEqual([...decoded.payload.slice(decoded.records[1].offset, decoded.records[1].offset + decoded.records[1].length)], [...png]);

  const env = { SATELLITE_FRAMES: { get: async (key, options) => {
    assert.equal(key, satellitePackageKey("sardegna", time));
    assert.equal(options.type, "arrayBuffer");
    return pack.buffer.slice(pack.byteOffset, pack.byteOffset + pack.byteLength);
  } } };
  for (const [product, ext, mime, bytes] of [["ir105", "jpg", "image/jpeg", jpg]]) {
    const url = new URL(`https://worker.test/satellite-frame/${product}/sardegna/${time}.${ext}`);
    assert.deepEqual(satellitePathParts(url), { layer: product, region: "sardegna", compactTime: time });
    const request = new Request(url, { headers: { Origin: "https://matteotidili.github.io" } });
    const response = await worker.fetch(request, env);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Content-Type"), mime);
    assert.equal(response.headers.get("Access-Control-Allow-Origin"), "https://matteotidili.github.io");
    assert.equal(response.headers.get("X-Satellite-Cache"), "HIT");
    assert.equal(response.headers.get("X-Satellite-Source"), "kv");
    assert.deepEqual([...new Uint8Array(await response.arrayBuffer())], [...bytes]);
  }

  for (const [product, ext] of [["cloudphase", "jpg"], ["snowfog", "jpg"], ["h40b", "png"], ["li", "png"]]) {
    const retiredUrl = new URL(`https://worker.test/satellite-frame/${product}/sardegna/${time}.${ext}`);
    assert.equal(satellitePathParts(retiredUrl), null);
    const retiredResponse = await worker.fetch(new Request(retiredUrl, {
      headers: { Origin: "https://matteotidili.github.io" },
    }), env);
    assert.equal(retiredResponse.status, 404);
  }

  const originalFetch = globalThis.fetch;
  let upstreamRequested = false;
  globalThis.fetch = async (input) => {
    upstreamRequested = true;
    const url = new URL(String(input));
    assert.equal(url.hostname, "view.eumetsat.int");
    assert.equal(url.searchParams.get("request"), "GetMap");
    return new Response(png, { headers: { "Content-Type": "image/png" } });
  };
  const missingEnv = { SATELLITE_FRAMES: { get: async () => null } };
  const missingRequest = new Request(`https://worker.test/satellite-frame/rdt/sardegna/${time}.png`, {
    headers: { Origin: "https://matteotidili.github.io" },
  });
  try {
    const missing = await worker.fetch(missingRequest, missingEnv);
    assert.equal(missing.status, 200);
    assert.equal(upstreamRequested, true);
    assert.equal(missing.headers.get("Access-Control-Allow-Origin"), "https://matteotidili.github.io");
    assert.equal(missing.headers.get("Location"), null);
    assert.equal(missing.headers.get("X-Satellite-Cache"), "MISS");
    assert.equal(missing.headers.get("X-Satellite-Source"), "eumetsat-fallback");
    assert.deepEqual([...new Uint8Array(await missing.arrayBuffer())], [...png]);
  } finally { globalThis.fetch = originalFetch; }
});

test("satellite status reports archive coverage and quota usage without exposing secrets", async () => {
  const stamp = new Date(Math.floor((Date.now() - 10 * 60_000) / 600_000) * 600_000)
    .toISOString().slice(0, 16).replace(/[-:]/g, "") + "Z";
  const today = new Date().toISOString().slice(0, 10).replace(/-/g, "");
  const frames = new Map([
    [`sat/v2/sardegna/${stamp}.smpk`, { metadata: { bytes: 100, products: [`vis06@${stamp}`, `ir105@${stamp}`] } }],
    [`sat/v2/overview/${stamp}.smpk`, { metadata: { bytes: 150, products: [`rdt@${stamp}`] } }],
    [`sat/v2/usage/${today}`, { metadata: { day: today, packageWrites: 2, counterWrites: 1, legacyTtlWrites: 0 } }],
  ]);
  const env = { SATELLITE_FRAMES: {
    list: async ({ prefix }) => ({ list_complete: true, keys: [...frames.entries()]
      .filter(([name]) => name.startsWith(prefix)).map(([name, value]) => ({ name, metadata: value.metadata })) }),
  } };
  const result = await worker.fetch(new Request("https://worker.test/satellite-status", {
    headers: { Origin: "https://matteotidili.github.io" },
  }), env);
  assert.equal(result.status, 200);
  const body = await result.json();
  assert.equal(body.packages, 2);
  assert.equal(body.storageBytesEstimate, 250);
  assert.equal(body.framesByRegion.sardegna, 1);
  assert.equal(body.productsByRegion.sardegna.vis06, 1);
  assert.equal(body.dailyWrites.estimate, 3);
  assert.equal(body.dailyWrites.freeLimit, 1000);
  assert.equal(body.latestFrameAt, stamp.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})Z$/, "$1-$2-$3T$4:$5:00Z"));
  assert.equal(JSON.stringify(body).includes("CLOUDFLARE_API_TOKEN"), false);
});

test("satellite manifest retains archived frames through the four-hour KV window without source requests or KV writes", async () => {
  // This frame is outside the old three-hour manifest cutoff but still inside
  // the four-hour TTL of the stored KV package.
  const stamp = new Date(Math.floor((Date.now() - 210 * 60_000) / 600_000) * 600_000)
    .toISOString().slice(0, 16).replace(/[-:]/g, "") + "Z";
  const products = ["ir105", "vis06", "sandwich", "rdt", "geocolour", "cloudtype"];
  const keys = ["overview", "sardegna"].map((region) => ({
    name: `sat/v2/${region}/${stamp}.smpk`,
    metadata: { products: products.map((product) => `${product}@${stamp}`) },
  }));
  const calls = [];
  const kv = {
    async list(options) { calls.push(options); return { keys, list_complete: true }; },
    async put() { assert.fail("manifest must not write KV"); },
    async get() { assert.fail("manifest must use listing metadata only"); },
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => assert.fail("manifest must not request EUMETSAT");
  try {
    const response = await worker.fetch(new Request("https://worker.test/satellite-manifest", {
      headers: { Origin: "https://matteotidili.github.io" },
    }), { SATELLITE_FRAMES: kv });
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("X-Satellite-Manifest-Source"), "kv-metadata");
    assert.equal(calls.length, 1);
    assert.equal(body.archiveWindowHours, 4);
    assert.deepEqual(body.products.map((item) => item.product), products);
    for (const product of body.products) {
      assert.deepEqual(product.frames, [stamp.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})Z$/, "$1-$2-$3T$4:$5:00Z")]);
      assert.equal(product.latestAgeMinutes >= 210 && product.latestAgeMinutes <= 219, true);
    }
    assert.equal(body.products.find((item) => item.product === "sandwich").sandwich_visible.layer, "mtg_fd:vis06_hrfi");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("six retained satellite products resolve to their WMS source and native output format", () => {
  const expected = {
    ir105: ["mtg_fd:ir105_hrfi", "image/jpeg"], vis06: ["mtg_fd:vis06_hrfi", "image/jpeg"],
    sandwich: ["mtg_fd:ir105_hrfi", "image/png"], rdt: ["msg_fes:rdt", "image/png"],
    geocolour: ["mtg_fd:rgb_geocolour", "image/png"], cloudtype: ["mtg_fd:rgb_cloudtype", "image/png"],
  };
  for (const [product, [layer, format]] of Object.entries(expected)) {
    const url = new URL(satellitePackSourceUrl(product, "sardegna", "20261205T1620Z"));
    assert.equal(url.searchParams.get("layers"), layer);
    assert.equal(url.searchParams.get("format"), format);
    assert.equal(url.searchParams.get("time"), "2026-12-05T16:20:00Z");
  }
  assert.equal(satellitePackSourceUrl("sandwich", "sardegna", "20261205T1620Z").includes("style_02"), true);
  for (const product of ["cloudphase", "snowfog", "h40b", "li"]) {
    assert.throws(() => satellitePackSourceUrl(product, "sardegna", "20261205T1620Z"), /Unknown satellite product/);
  }
});

test("detail image proxy accepts bounded native-resolution requests and blocks arbitrary WMS paths", async () => {
  const projectX = (lon) => 6378137 * lon * Math.PI / 180;
  const projectY = (lat) => 6378137 * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360));
  const bbox = [projectX(8), projectY(39), projectX(10), projectY(41)].join(",");
  const time = new Date(Math.floor((Date.now() - 60 * 60_000) / 600_000) * 600_000)
    .toISOString().slice(0, 16).replace(/[-:]/g, "") + "Z";
  const url = new URL(`https://worker.test/satellite-detail/geocolour/${time}.png`);
  url.searchParams.set("bbox", bbox);
  url.searchParams.set("width", "2048");
  url.searchParams.set("height", "2355");
  const resource = satelliteDetailPathParts(url, Date.now());
  assert.deepEqual(resource, { product: "geocolour", compactTime: time, width: 2048, height: 2355, bbox });
  const source = new URL(satelliteDetailSourceUrl(resource));
  assert.equal(source.hostname, "view.eumetsat.int");
  assert.equal(source.searchParams.get("layers"), "mtg_fd:rgb_geocolour");
  assert.equal(source.searchParams.get("bbox"), bbox);
  assert.equal(source.searchParams.get("width"), "2048");
  assert.equal(source.searchParams.get("height"), "2355");

  const outside = new URL(url);
  outside.searchParams.set("bbox", "999999999,0,1000000000,1");
  assert.equal(satelliteDetailPathParts(outside, Date.now()), null);
  const tooLarge = new URL(url);
  tooLarge.searchParams.set("height", "9000");
  assert.equal(satelliteDetailPathParts(tooLarge, Date.now()), null);

  const originalFetch = globalThis.fetch;
  let upstreamCalls = 0;
  globalThis.fetch = async (input) => {
    upstreamCalls++;
    assert.equal(new URL(String(input)).hostname, "view.eumetsat.int");
    return new Response(new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), {
      headers: { "Content-Type": "image/png" },
    });
  };
  try {
    const response = await worker.fetch(new Request(url, { headers: { Origin: "https://matteotidili.github.io" } }));
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("Location"), null);
    assert.equal(response.headers.get("X-Satellite-Source"), "eumetsat-detail");
    assert.equal(response.headers.get("Access-Control-Allow-Origin"), "https://matteotidili.github.io");
    assert.equal(upstreamCalls, 1);
    const rejected = await worker.fetch(new Request(outside, { headers: { Origin: "https://matteotidili.github.io" } }));
    assert.equal(rejected.status, 400);
    assert.equal(upstreamCalls, 1);
  } finally { globalThis.fetch = originalFetch; }
});

test("satellite capture archives only the six retained products with one KV write per region and time", async () => {
  const originalFetch = globalThis.fetch;
  const store = new Map();
  const mtg10 = "2026-12-05T16:00:00Z/2026-12-05T16:10:00Z/PT10M";
  const li5 = "2026-12-05T16:00:00Z/2026-12-05T16:20:00Z/PT5M";
  const rdt15 = "2026-12-05T16:00:00Z/2026-12-05T16:00:00Z/PT15M";
  const intervals = {
    "mtg_fd:ir105_hrfi": mtg10, "mtg_fd:vis06_hrfi": mtg10, "mtg_fd:rgb_geocolour": mtg10,
    "mtg_fd:rgb_cloudtype": mtg10, "mtg_fd:rgb_cloudphase": mtg10, "mtg_fd:rgb_snow": mtg10,
    "mtg_fd:h40b": mtg10, "mtg_fd:li_afa": li5, "msg_fes:rdt": rdt15,
  };
  const xml = Object.entries(intervals).map(([name, interval]) =>
    // EUMETView places the timestamp range on a parent group Layer for these
    // products; the Worker must inherit it instead of treating them as empty.
    `<Layer><Name>group:${name.split(":").at(-1)}</Name><Dimension name="time">${interval}</Dimension><Layer><Name>${name}</Name></Layer></Layer>`).join("");
  const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0x01, 0x02]);
  const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x01, 0x02]);
  const requested = [];
  const listPrefixes = [];
  let putCount = 0;
  globalThis.fetch = async (input) => {
    const url = new URL(String(input));
    if (url.searchParams.get("request") === "GetCapabilities") return new Response(xml, { headers: { "Content-Type": "application/xml" } });
    requested.push(url);
    const isPng = url.searchParams.get("format") === "image/png";
    const body = isPng ? png : jpeg;
    return new Response(body, { headers: { "Content-Type": isPng ? "image/png" : "image/jpeg" } });
  };
  const env = { SATELLITE_FRAMES: {
    list: async ({ prefix }) => {
      listPrefixes.push(prefix);
      return { list_complete: true, keys: [...store.entries()].filter(([name]) => name.startsWith(prefix))
        .map(([name, value]) => ({ name, metadata: value.metadata })) };
    },
    put: async (name, value, options) => {
      putCount++;
      store.set(name, { value: typeof value === "string" ? value : new Uint8Array(value), metadata: options.metadata,
        expirationTtl: options.expirationTtl });
    },
    get: async (name) => {
      const item = store.get(name);
      return item ? item.value.buffer.slice(item.value.byteOffset, item.value.byteOffset + item.value.byteLength) : null;
    },
  } };
  try {
    const [result, concurrentResult] = await Promise.all([
      captureSatelliteFrames(env, Date.parse("2026-12-05T16:30:00Z")),
      captureSatelliteFrames(env, Date.parse("2026-12-05T16:30:00Z")),
    ]);
    assert.deepEqual(concurrentResult, result);
    assert.equal(result.availableTimes, 2);
    assert.equal(result.stored, 4);
    assert.equal(store.size, 5); // four region/time packages plus the daily quota counter
    assert.ok(result.attemptedSubrequests <= 45, "archive leaves redirect/subrequest headroom under the Free plan limit");
    assert.equal(result.dailyPackageWrites, 4);
    assert.equal(result.dailyCounterWrites, 1);
    assert.equal(result.dailyTotalWritesEstimate, 5);
    assert.deepEqual(listPrefixes, ["sat/v2/", "sat/v1/"]);
    assert.equal(requested.some((url) => url.searchParams.get("layers") === "msg_fes:rdt"), true);
    for (const layer of ["mtg_fd:rgb_cloudphase", "mtg_fd:rgb_snow", "mtg_fd:h40b", "mtg_fd:li_afa"]) {
      assert.equal(requested.some((url) => url.searchParams.get("layers") === layer), false);
    }
    assert.equal(requested.some((url) => url.searchParams.get("layers") === "mtg_fd:rgb_geocolour"), true);
    assert.deepEqual(JSON.parse(store.get("sat/v2/usage/20261205").value), {
      day: "20261205", packageWrites: 4, counterWrites: 1, legacyTtlWrites: 0,
    });
    const sample = store.get("sat/v2/sardegna/20261205T1610Z.smpk");
    const decoded = decodeSatellitePack(sample.value.buffer);
    const infrared = decoded.records.find((record) => record.product === "ir105");
    assert.deepEqual([...decoded.payload.slice(infrared.offset, infrared.offset + infrared.length)], [...jpeg]);
    const transparentProduct = decoded.records.find((record) => record.product === "sandwich");
    assert.equal(transparentProduct.mime, "image/png");
    assert.equal(decoded.records.some((record) => ["cloudphase", "snowfog", "h40b", "li"].includes(record.product)), false);
    assert.equal(sample.metadata.bounds[0][0], 37.8);
    assert.equal(sample.metadata.projection, "EPSG:3857");
    assert.equal(sample.metadata.time, "2026-12-05T16:10:00Z");
    assert.equal(sample.metadata.products.includes("ir105@20261205T1610Z"), true);
    assert.equal(sample.metadata.writesByDay["20261205"], 1);
    assert.equal(sample.expirationTtl, 4 * 60 * 60);
    assert.equal(sample.value.byteLength < 25 * 1024 * 1024, true);
    assert.ok(requested.length < 50);

    const putsAfterFirstCapture = putCount;
    requested.length = 0;
    const reused = await captureSatelliteFrames(env, Date.parse("2026-12-05T16:30:00Z"));
    assert.equal(reused.stored, 0);
    assert.equal(requested.length, 0, "second capture must make no WMS GetMap requests for archived frames");
    assert.equal(putCount, putsAfterFirstCapture, "second capture must not rewrite packs or the daily counter");
    assert.equal(reused.dailyTotalWritesEstimate, result.dailyTotalWritesEstimate);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("daily KV quota guard accounts for package and counter writes and preserves a 100-write reserve", async () => {
  const originalFetch = globalThis.fetch;
  const requests = [];
  let puts = 0;
  const today = "20261205";
  const usageKey = `sat/v2/usage/${today}`;
  const usageMetadata = { day: today, packageWrites: 750, counterWrites: 150 };
  globalThis.fetch = async (input) => {
    const url = new URL(String(input));
    if (url.searchParams.get("request") === "GetCapabilities") {
      const interval = "2026-12-05T16:00:00Z/2026-12-05T16:00:00Z/PT10M";
      return new Response(`<Layer><Name>mtg_fd:ir105_hrfi</Name><Dimension name="time">${interval}</Dimension></Layer>`);
    }
    requests.push(url);
    throw new Error("GetMap must not run when the KV write budget is exhausted");
  };
  const env = { SATELLITE_FRAMES: {
    list: async ({ prefix }) => ({ list_complete: true, keys: prefix === "sat/v2/" ? [{ name: usageKey, metadata: usageMetadata }] : [] }),
    put: async () => { puts++; },
    get: async () => null,
    delete: async () => { throw new Error("explicit KV deletes are not part of archive expiry"); },
  } };
  try {
    const result = await captureSatelliteFrames(env, Date.parse("2026-12-05T16:30:00Z"));
    assert.equal(result.dailyTotalWritesEstimate, 900);
    assert.equal(result.stored, 0);
    assert.equal(requests.length, 0);
    assert.equal(puts, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("failed package writes are conservatively included in the daily usage record", async () => {
  const originalFetch = globalThis.fetch;
  const originalConsoleError = console.error;
  const putAttempts = [];
  const interval = "2026-12-05T16:00:00Z/2026-12-05T16:00:00Z/PT10M";
  globalThis.fetch = async (input) => {
    const url = new URL(String(input));
    if (url.searchParams.get("request") === "GetCapabilities") {
      return new Response(`<Layer><Name>mtg_fd:ir105_hrfi</Name><Dimension name="time">${interval}</Dimension></Layer>`);
    }
    return new Response(new Uint8Array([0xff, 0xd8, 0xff]), { headers: { "Content-Type": "image/jpeg" } });
  };
  const env = { SATELLITE_FRAMES: {
    list: async () => ({ list_complete: true, keys: [] }),
    put: async (name, value, options) => {
      putAttempts.push(name);
      if (name.endsWith(".smpk")) throw new Error("simulated KV write failure");
      assert.equal(name, "sat/v2/usage/20261205");
      assert.equal(options.expirationTtl, 48 * 60 * 60);
    },
    get: async () => null,
  } };
  try {
    console.error = () => {};
    const result = await captureSatelliteFrames(env, Date.parse("2026-12-05T16:00:00Z"));
    assert.equal(result.stored, 0);
    assert.equal(result.dailyPackageWrites, 2);
    assert.equal(result.dailyCounterWrites, 1);
    assert.equal(result.dailyTotalWritesEstimate, 3);
    assert.equal(putAttempts[0], "sat/v2/usage/20261205");
    assert.equal(putAttempts[1].endsWith(".smpk"), true);
  } finally {
    console.error = originalConsoleError;
    globalThis.fetch = originalFetch;
  }
});

test("legacy v1 frames receive an expiry instead of explicit deletion", async () => {
  const originalFetch = globalThis.fetch;
  const now = Date.parse("2026-12-05T16:30:00Z");
  const oldKey = "sat/v1/ir105/sardegna/20261205T1620Z.jpg";
  const oldBytes = new Uint8Array([0xff, 0xd8, 0xff, 0x01]);
  const store = new Map([[oldKey, { value: oldBytes, metadata: { bytes: oldBytes.byteLength } }]]);
  const putAttempts = [];
  globalThis.fetch = async () => new Response("<Capabilities/>");
  const env = { SATELLITE_FRAMES: {
    list: async ({ prefix }) => ({ list_complete: true, keys: [...store.entries()]
      .filter(([name]) => name.startsWith(prefix)).map(([name, item]) => ({ name, metadata: item.metadata, expiration: item.expiration })) }),
    get: async (name) => {
      const value = store.get(name)?.value;
      return value ? value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength) : null;
    },
    put: async (name, value, options) => {
      putAttempts.push(name);
      const bytes = typeof value === "string" ? value : new Uint8Array(value);
      store.set(name, { value: bytes, metadata: options.metadata, expiration: Math.floor(now / 1000) + options.expirationTtl });
    },
    delete: async () => { throw new Error("legacy expiration must not use delete"); },
  } };
  try {
    const result = await captureSatelliteFrames(env, now);
    assert.equal(result.dailyLegacyTtlWrites, 1);
    assert.equal(result.dailyTotalWritesEstimate, 2);
    assert.deepEqual([...store.get(oldKey).value], [...oldBytes]);
    assert.equal(store.get(oldKey).expiration, Math.floor(now / 1000) + 13_800);
    assert.deepEqual(putAttempts, ["sat/v2/usage/20261205", oldKey]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
