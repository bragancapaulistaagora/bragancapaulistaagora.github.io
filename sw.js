// Service worker: opens the site at once from the copy saved on the phone and looks for newer data
// behind it. When a check ends, index.html gets a message and redraws that card.
const CACHE = "bragancapaulistaagora-v2";      // same name in index.html; raise both when a font changes
const SAVED_APIS = ["api.open-meteo.com", "air-quality-api.open-meteo.com", "brasilapi.com.br"];
const HOME = new URL("./", location.href).href;
const CHECK_LIMIT = 30000;                     // give up on a check after this long
const PAGE_LIMIT = 3000;                       // the other pages wait this long before using the saved copy
const HOLD_OK = 60000, HOLD_FAILED = 10000;    // no new check of the same address for this long

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(Promise.all([HOME, new URL("fonts/lexend-latin.woff2", HOME).href]
    .map(key => fetch(key, {cache:"no-cache"}).then(r => save(key, r)).catch(() => {}))));
});
self.addEventListener("activate", (event) => event.waitUntil((async () => {
  for(const name of await caches.keys()) if(name !== CACHE) await caches.delete(name);
  await self.clients.claim();
})()));

self.addEventListener("fetch", (event) => {
  const request = event.request, url = new URL(request.url), own = url.origin === location.origin;
  if(request.method !== "GET" || !(own || SAVED_APIS.includes(url.hostname))) return;
  let key = own ? url.origin + url.pathname : url.href;   // our own files: ignore the query string
  if(key === HOME + "index.html") key = HOME;
  const answer = own && url.pathname.endsWith(".woff2") ? savedOnly(request, key)
    : request.mode === "navigate" && key !== HOME ? newestFirst(event, request, key)
    : savedFirst(event, request, key);
  event.respondWith(answer.catch(() => fetch(request)));
});

async function save(key, response){
  if(response.ok) await (await caches.open(CACHE)).put(key, response.clone());
  return response;
}
const findSaved = async (key) => (await caches.open(CACHE)).match(key);

// Fonts never change under the same name
async function savedOnly(request, key){
  return await findSaved(key) || save(key, await fetch(request));
}

// The topic pages carry their numbers in the HTML and don't refresh themselves, so the network goes first
async function newestFirst(event, request, key){
  const network = fetch(request).then(r => save(key, r)), saved = await findSaved(key);
  event.waitUntil(network.catch(() => {}));
  if(!saved) return network;
  return Promise.race([network.catch(() => saved), new Promise(done => setTimeout(done, PAGE_LIMIT, saved))]);
}

// Home page and data. The X-Saved header tells the page it got a saved copy: it holds the id of the
// check still running, or "failed" when the last one got no answer.
const checks = new Map();   // address -> {id, until}; "until" only exists once the check has ended
async function savedFirst(event, request, key){
  const saved = await findSaved(key);
  if(!saved) return save(key, await fetch(request));
  let check = checks.get(key);
  if(!check || check.until < Date.now()){
    check = {id: Math.random().toString(36).slice(2)};
    checks.set(key, check);
    event.waitUntil(lookForNewer(key, check));
  }
  if(check.until && check.id !== "failed") return saved;   // confirmed a moment ago
  const headers = new Headers(saved.headers);
  headers.set("X-Saved", check.id);
  return new Response(saved.body, {status: saved.status, statusText: saved.statusText, headers});
}
async function lookForNewer(key, check){
  const id = check.id, stop = new AbortController(), timer = setTimeout(() => stop.abort(), CHECK_LIMIT);
  let ok = false;
  try{
    const response = await fetch(key, {cache:"no-cache", signal:stop.signal, priority: key === HOME ? "low" : "auto"});
    await save(key, response);   // waits for the whole file, so the time limit covers the download too
    ok = response.ok;
  }catch(e){}
  clearTimeout(timer);
  if(!ok) check.id = "failed";
  check.until = Date.now() + (ok ? HOLD_OK : HOLD_FAILED);
  for(const client of await self.clients.matchAll({type:"window"})) client.postMessage({checked: key, id});
}
