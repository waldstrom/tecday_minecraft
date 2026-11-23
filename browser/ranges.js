/* Guard national COG range reads before the synchronous worker reader sees a body. */
self.addEventListener("install", event => event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (url.origin !== location.origin || url.pathname !== new URL("_cog", self.registration.scope).pathname) return;
  if (event.request.method !== "GET") {
    event.respondWith(Promise.resolve(new Response("Nur GET erlaubt", {status: 405})));
    return;
  }
  event.respondWith(readRange(url).catch(error => new Response(String(error), {status: 502})));
});

async function readRange(request) {
  const parameters = request.searchParams;
  let source;
  try { source = new URL(parameters.get("url")); }
  catch { return new Response("Ungültige Datenquelle", {status: 400}); }
  const start = Number(parameters.get("start"));
  const end = Number(parameters.get("end"));
  if (source.protocol !== "https:" || source.port || source.username || source.password ||
      !["zhc-c.s3.cloud.switch.ch", "data.geo.admin.ch"].includes(source.hostname) ||
      !/^\d+$/.test(parameters.get("start") || "") || !/^\d+$/.test(parameters.get("end") || "") ||
      !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end < start || end-start >= 262144) {
    return new Response("Ungültiger Bereich", {status: 400});
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 45000);
  try {
    const remote = await fetch(source.href, {headers: {Range: `bytes=${start}-${end}`}, redirect: "error", credentials: "omit", signal: controller.signal});
    if (remote.status !== 206 || !remote.body) {
      if (remote.body) await remote.body.cancel();
      throw Error("Der Datenanbieter erlaubt keinen Teilabruf (HTTP " + remote.status + ").");
    }
    const range = remote.headers.get("Content-Range");
    if (range && !range.startsWith(`bytes ${start}-${end}/`)) {
      await remote.body.cancel();
      throw Error("Unerwartete Bereichsantwort.");
    }
    const expected = end - start + 1, result = new Uint8Array(expected);
    const reader = remote.body.getReader();
    let size = 0;
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      if (size + value.length > expected) {
        await reader.cancel();
        throw Error("Bereichsantwort zu groß.");
      }
      result.set(value, size);
      size += value.length;
    }
    if (size !== expected) throw Error("Unvollständiger Bereichsabruf.");
    return new Response(result, {headers: {"Content-Type":"application/octet-stream", "Cache-Control":"no-store"}});
  } finally {
    clearTimeout(timeout);
  }
}
