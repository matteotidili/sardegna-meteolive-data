import test from "node:test";
import assert from "node:assert/strict";
import worker, { pathParts, rangeAllowed, satellitePathParts, satellitePackageKey, encodeSatellitePack,
  decodeSatellitePack, satellitePackSourceUrl, satelliteDetailPathParts, satelliteDetailSourceUrl,
  SatelliteArchive, captureSatelliteFrames, satelliteManifestResponse } from "../src/index.js";

function attach(env, initial) {
  let stored=initial, ready;
  const storage={
    get:async()=>structuredClone(stored),
    put:async(k,v)=>{stored=structuredClone(v);},
  };
  const instance=new SatelliteArchive({storage,blockConcurrencyWhile:fn=>{ready=fn();}},env);
  env.ARCHIVE={idFromName:x=>x,get:()=>({fetch:async(url,init)=>{
    await ready;
    return instance.fetch(new Request(url,init));
  }})};
  return {env,ready,state:()=>structuredClone(stored)};
}
const tag = "arome-numeric-20261202T06Z";
const pack = "arome-t2m-20261202T06Z.pack";

test("accepts only matching release assets and known parameters", () => {
  assert.deepEqual(pathParts(new URL(`https://worker.test/numeric/${tag}/${pack}`)), { tag, filename: pack });
  assert.equal(pathParts(new URL(`https://worker.test/numeric/${tag}/arome-unknown-20261202T06Z.pack`)), null);
  assert.equal(pathParts(new URL(`https://worker.test/numeric/${tag}/arome-t2m-20261202T00Z.pack`)), null);
});

test("accepts immutable progressive shard releases and rejects cross-shard asset names", () => {
  const run = "20261203T120000Z";
  function attach(env, initial) {
  let stored=initial, ready;
  const storage={
    get:async()=>structuredClone(stored),
    put:async(k,v)=>{stored=structuredClone(v);},
  };
  const instance=new SatelliteArchive({storage,blockConcurrencyWhile:fn=>{ready=fn();}},env);
  env.ARCHIVE={idFromName:x=>x,get:()=>({fetch:async(url,init)=>{
    await ready;
    return instance.fetch(new Request(url,init));
  }})};
  return {env,ready,state:()=>structuredClone(stored)};
}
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
  attach(env,{initialized:true,packs:[{stamp:time,ids:[time+"/sardegna/ir105"],key:satellitePackageKey("sardegna",time),expires:Infinity}]});
  const realNow=Date.now;
  Date.now=()=>Date.parse("2026-12-05T16:30:00Z");
  try {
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

  } finally { Date.now=realNow; }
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
  const missingRequest = new Request(`https://worker.test/satellite-frame/cloudtype/sardegna/${time}.png`, {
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
    [`sat/v2/overview/${stamp}.smpk`, { metadata: { bytes: 150, products: [`sandwich@${stamp}`] } }],
    [`sat/v2/usage/${today}`, { metadata: { day: today, packageWrites: 2, counterWrites: 1, legacyTtlWrites: 0 } }],
  ]);
  const env = { SATELLITE_FRAMES: {
    list: async ({ prefix }) => ({ list_complete: true, keys: [...frames.entries()]
      .filter(([name]) => name.startsWith(prefix)).map(([name, value]) => ({ name, metadata: value.metadata })) }),
  } };
  await attach(env).ready;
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
  const products = ["ir105", "vis06", "sandwich", "geocolour", "cloudtype"];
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
  const harness=attach({SATELLITE_FRAMES:kv});
  await harness.ready;
  assert.equal(calls.length,1);
  calls.length=0;
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => assert.fail("manifest must not request EUMETSAT");
  try {
    const response = await worker.fetch(new Request("https://worker.test/satellite-manifest", {
      headers: { Origin: "https://matteotidili.github.io" },
    }), harness.env);
    const body = await response.json();
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("X-Satellite-Manifest-Source"), "archive-index");
    assert.equal(calls.length, 0);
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

test("five retained satellite products resolve to their WMS source and native output format", () => {
  const expected = {
    ir105: ["mtg_fd:ir105_hrfi", "image/jpeg"], vis06: ["mtg_fd:vis06_hrfi", "image/jpeg"],
    sandwich: ["mtg_fd:ir105_hrfi", "image/png"],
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

test("one immutable delta per timestamp, restart, partial writes, retries, UTC rollover and concurrency", async t => {
  const now=Date.parse("2026-12-05T16:30:00Z");
  let clock=now;
  t.mock.method(Date,"now",()=>clock);
  const store=new Map();
  let puts=0,lists=0,requested=0,fail=false,late=false;
  const kv={
    list:async()=>{lists++;return {keys:[],list_complete:true};},
    put:async(key,value,opts)=>{
      assert.equal(opts.expirationTtl,14400);
      assert.ok(value.length<25*1024*1024);
      assert.equal(store.has(key),false);
      store.set(key,value);
      puts++;
      if (fail) throw Error("reply lost");
    },
    get:async key=>store.get(key)?.buffer,
  };
  t.mock.method(globalThis,"fetch",async raw=>{
    const params=new URL(raw).searchParams;
    if (params.get("request")==="GetCapabilities") {
      const xml=["ir105_hrfi","vis06_hrfi","rgb_geocolour","rgb_cloudtype"].map(name=>{
        const start=new Date(clock-1200000).toISOString();
        const end=new Date(clock-600000).toISOString();
        return `<Layer><Dimension name="time">${start}/${end}/PT10M</Dimension><Layer><Name>mtg_fd:${name}</Name></Layer></Layer>`;
      }).join("");
      return new Response(xml);
    }
    requested++;
    if (late && params.get("layers")==="mtg_fd:rgb_cloudtype") return new Response("",{status:503});
    const mime=params.get("format");
    return new Response(new Uint8Array(mime==="image/png"?[137,80,78,71,13,10,26,10]:[255,216,255]),{headers:{"Content-Type":mime}});
  });
  const a=attach({SATELLITE_FRAMES:kv});
  await a.ready;
  const [first,other]=await Promise.all([captureSatelliteFrames(a.env,clock),captureSatelliteFrames(a.env,clock)]);
  assert.equal(first.outcome,"ok");
  assert.equal(other.outcome,"overlap");
  assert.equal(first.acquired,20);
  assert.equal(puts,2);
  assert.equal(requested,20);
  assert.equal(decodeSatellitePack([...store.values()][0].buffer).records.length,10);
  const b=attach({SATELLITE_FRAMES:kv},a.state());
  assert.equal((await captureSatelliteFrames(b.env,clock)).duplicates,1);
  const repeat=await captureSatelliteFrames(b.env,clock+1);
  assert.equal(repeat.unchanged,20);
  assert.equal(repeat.writes,0);
  assert.equal(lists,1);
  assert.equal(puts,2);
  clock+=600000;
  late=true;
  const part=await captureSatelliteFrames(b.env,clock);
  assert.equal(part.outcome,"partial");
  assert.equal(part.acquired,8);
  late=false;
  fail=true;
  clock+=600000;
  const lost=await captureSatelliteFrames(b.env,clock);
  assert.equal(lost.outcome,"error");
  assert.equal(lost.attempts,1);
  assert.equal(lost.writes,0);
  fail=false;
  clock+=600000;
  const recovery=await captureSatelliteFrames(b.env,clock);
  assert.equal(recovery.recovered,1);
  assert.equal(recovery.reads,1);
  assert.equal(recovery.outcome,"ok");
  const saved=b.state();
  saved.days["2026-12-05"].attempts=800;
  const c=attach({SATELLITE_FRAMES:kv},saved);
  clock+=600000;
  const capped=await captureSatelliteFrames(c.env,clock);
  assert.equal(capped.writes,0);
  assert.equal(capped.outcome,"error");
  clock+=9*3600000;
  const fresh=await captureSatelliteFrames(c.env,clock);
  assert.equal(fresh.writes,2);
  assert.equal(c.state().packs.length,2);
  assert.equal(lists,1);
});

test("failed migration reads only known archive keys, once, and never invents regional coverage", async t => {
  const now=Date.parse("2026-12-23T14:49:48Z");
  t.mock.method(Date,"now",()=>now);
  let reads=0,lists=0;
  const stamp="20261223T1420Z";
  const kv={
    async list(){ lists++; throw Error("unavailable"); },
    async get(){ reads++; return {packageWrites:400,counterWrites:136}; },
    async getWithMetadata(key,{type}){
      assert.equal(type,"stream");
      reads++;
      if (!key.endsWith(stamp+".smpk")) return {value:null,metadata:null};
      return {value:new ReadableStream(),metadata:{bytes:300,products:[
        "ir105@"+stamp, "retired@"+stamp, ...(key.includes("overview") ? ["vis06@"+stamp] : [])
      ]}};
    },
  };
  const a=attach({SATELLITE_FRAMES:kv});
  await a.ready;
  const b=attach({SATELLITE_FRAMES:kv},a.state());
  await b.ready;
  const manifest=await (await satelliteManifestResponse(b.env,"")).json();
  assert.equal(manifest.listOperations,0);
  assert.equal(manifest.products.length,5);
  assert.equal(manifest.products.find(p=>p.product==="ir105").frames.length,1);
  assert.equal(manifest.products.find(p=>p.product==="vis06").frames.length,0);
  assert.equal(lists,1);
  assert.equal(reads,49);
  assert.equal(b.state().days["2026-12-23"].imported,536);
});

test("numeric edge isolates intervals, keeps exact 206, CORS and skips errors and If-Range", async () => {
  const savedFetch = globalThis.fetch, savedCaches = globalThis.caches;
  const entries = new Map();
  let calls = 0, reject = true;
  globalThis.caches = {default:{
    match: async key => entries.get(key.url)?.clone(),
    put: async (key, value) => {
      assert.equal(value.status, 200);
      assert.equal(value.headers.has("Content-Range"), false);
      entries.set(key.url, value);
    },
  }};
  globalThis.fetch = async (_, {headers}) => {
    calls++;
    if (reject) return new Response(null, {status:429});
    if (!headers.has("Range")) return Response.json({schema_version:1});
    const interval = headers.get("Range").split("=")[1];
    return new Response(new Uint8Array([Number(interval.split("-")[0]), 8, 7]), {
      status:206, headers:{"Content-Length":"3","Content-Range":"bytes "+interval+"/30"}
    });
  };
  const get = (file, headers = {}) => worker.fetch(new Request("https://worker.test/numeric/"+tag+"/"+file, {headers}));
  try {
    const index = pack.replace(".pack", ".index.json");
    assert.equal((await get(index)).status,429);
    assert.equal(entries.size,0);
    reject = false;
    assert.equal((await get(index)).status,200);
    assert.equal((await get(index)).headers.get("X-Numeric-Cache"),"HIT");
    await get(pack,{Range:"bytes=0-2"});
    await get(pack,{Range:"bytes=3-5"});
    const res = await get(pack,{Range:"bytes=0-2",Origin:"https://matteotidili.github.io"});
    assert.equal(calls,4);
    assert.equal(res.headers.get("Access-Control-Allow-Origin"),"https://matteotidili.github.io");
    assert.equal(res.status,206);
    assert.equal(res.headers.get("Content-Range"),"bytes 0-2/30");
    assert.deepEqual([...new Uint8Array(await res.arrayBuffer())],[0,8,7]);
    await get(pack,{Range:"bytes=0-2","If-Range":'"revision"'});
    assert.equal(calls,5);
    assert.equal(entries.size,3);
  } finally { globalThis.fetch=savedFetch; globalThis.caches=savedCaches; }
});
