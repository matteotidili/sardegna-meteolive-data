import test from "node:test";
import assert from "node:assert/strict";
import worker, { pathParts, rangeAllowed } from "../src/index.js";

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
