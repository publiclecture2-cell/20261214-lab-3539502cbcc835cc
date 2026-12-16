const version = 'semi-radar-v5';
const shell = ['/', '/index.html', '/images/cover-wafer.png',
  '/fonts/MaruBuri-Regular.woff2', '/fonts/MaruBuri-Bold.woff2'];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(version).then(cache => cache.addAll(shell)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith('semi-radar-') && key !== version) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  // Live headline data must retain its visible checked time and network failure state.
  if (url.pathname === '/headlines.json' || url.pathname.startsWith('/admin')) return;
  if (request.mode !== 'navigate' && !shell.includes(url.pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(version);
    try {
      const response = await fetch(request);
      if (response.ok) await cache.put(request, response.clone());
      return response;
    } catch {
      return (await cache.match(request)) || new Response('인터넷 연결 후 페이지를 다시 열어 주세요.', {
        status: 503, headers: {'Content-Type': 'text/plain; charset=utf-8'}
      });
    }
  })());
});
