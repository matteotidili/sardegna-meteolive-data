import test from "node:test";
import assert from "node:assert/strict";
import worker, { pathParts, rangeAllowed, satellitePathParts, satellitePackageKey, encodeSatellitePack,
  decodeSatellitePack, satellitePackSourceUrl, captureSatelliteFrames } from "../src/index.js";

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

  const missingEnv = { SATELLITE_FRAMES: { get: async () => null } };
  const missingRequest = new Request(`https://worker.test/satellite-frame/rdt/sardegna/${time}.png`, {
    headers: { Origin: "https://matteotidili.github.io" },
  });
  const missing = await worker.fetch(missingRequest, missingEnv);
  assert.equal(missing.status, 302);
  assert.equal(missing.headers.get("Access-Control-Allow-Origin"), "https://matteotidili.github.io");
  assert.match(missing.headers.get("Location"), /msg_fes\/rdt\/ows/);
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

test("satellite capture archives only the six retained products with one KV write per region and time", async () => {
  const originalFetch = globalThis.fetch;
  const store = new Map();
  const mtg10 = "2026-12-05T16:00:00Z/2026-12-05T16:20:00Z/PT10M";
  const li5 = "2026-12-05T16:00:00Z/2026-12-05T16:20:00Z/PT5M";
  const rdt15 = "2026-12-05T16:00:00Z/2026-12-05T16:15:00Z/PT15M";
  const intervals = {
    "mtg_fd:ir105_hrfi": mtg10, "mtg_fd:vis06_hrfi": mtg10, "mtg_fd:rgb_geocolour": mtg10,
    "mtg_fd:rgb_cloudtype": mtg10, "mtg_fd:rgb_cloudphase": mtg10, "mtg_fd:rgb_snow": mtg10,
    "mtg_fd:h40b": mtg10, "mtg_fd:li_afa": li5, "msg_fes:rdt": rdt15,
  };
  const xml = Object.entries(intervals).map(([name, interval]) =>
    `<Layer><Name>${name}</Name><Dimension name="time">${interval}</Dimension></Layer>`).join("");
  const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0x01, 0x02]);
  const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x01, 0x02]);
  const requested = [];
  globalThis.fetch = async (input) => {
    const url = new URL(String(input));
    if (url.searchParams.get("request") === "GetCapabilities") return new Response(xml, { headers: { "Content-Type": "application/xml" } });
    requested.push(url);
    const isPng = url.searchParams.get("format") === "image/png";
    const body = isPng ? png : jpeg;
    return new Response(body, { headers: { "Content-Type": isPng ? "image/png" : "image/jpeg" } });
  };
  const env = { SATELLITE_FRAMES: {
    list: async () => ({ keys: [...store.entries()].map(([name, value]) => ({ name, metadata: value.metadata })) }),
    put: async (name, value, options) => store.set(name, {
      value: typeof value === "string" ? value : new Uint8Array(value), metadata: options.metadata,
    }),
    get: async (name) => {
      const item = store.get(name);
      return item ? item.value.buffer.slice(item.value.byteOffset, item.value.byteOffset + item.value.byteLength) : null;
    },
  } };
  try {
    const result = await captureSatelliteFrames(env, Date.parse("2026-12-05T16:30:00Z"));
    assert.equal(result.availableTimes, 4);
    assert.equal(result.stored, 8);
    assert.equal(store.size, 9); // eight region/time packages plus the persistent quota counter
    assert.ok(result.attemptedSubrequests <= 49);
    assert.equal(result.dailyPackageWrites, 8);
    assert.equal(result.dailyTotalWritesEstimate, 296);
    assert.equal(requested.some((url) => url.searchParams.get("layers") === "msg_fes:rdt"), true);
    for (const layer of ["mtg_fd:rgb_cloudphase", "mtg_fd:rgb_snow", "mtg_fd:h40b", "mtg_fd:li_afa"]) {
      assert.equal(requested.some((url) => url.searchParams.get("layers") === layer), false);
    }
    assert.equal(requested.some((url) => url.searchParams.get("layers") === "mtg_fd:rgb_geocolour"), true);
    assert.deepEqual(JSON.parse(store.get("sat/v2/usage/20261205").value), { day: "20261205", packageWrites: 8 });
    const sample = store.get("sat/v2/sardegna/20261205T1620Z.smpk");
    const decoded = decodeSatellitePack(sample.value.buffer);
    const infrared = decoded.records.find((record) => record.product === "ir105");
    assert.deepEqual([...decoded.payload.slice(infrared.offset, infrared.offset + infrared.length)], [...jpeg]);
    const transparentProduct = decoded.records.find((record) => record.product === "sandwich");
    assert.equal(transparentProduct.mime, "image/png");
    assert.equal(decoded.records.some((record) => ["cloudphase", "snowfog", "h40b", "li"].includes(record.product)), false);
    assert.equal(sample.metadata.bounds[0][0], 37.8);
    assert.equal(sample.metadata.projection, "EPSG:3857");
    assert.equal(sample.metadata.time, "2026-12-05T16:20:00Z");
    assert.equal(sample.metadata.products.includes("ir105@20261205T1620Z"), true);
    assert.equal(sample.metadata.writesByDay["20261205"], 1);
    assert.equal(sample.value.byteLength < 25 * 1024 * 1024, true);
    assert.ok(requested.length < 50);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
