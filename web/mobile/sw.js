/* WAI Studio – Handy: zeigt Meldungen an, auch wenn die App zu ist (Server: app/webpush.py; chat = der Chat, um den es
   geht: Antippen öffnet genau ihn), und öffnet die App auch
   dann, wenn der PC nicht antwortet – sie zeigt dann den Hinweis (Off in app.js). Gespeichert wird dafür nur die leere
   Oberfläche (SHELL in app.js), keine Bilder und keine Daten. Antwortet der PC, kommt immer alles frisch von dort. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('fetch', e => {
  const q = e.request, u = new URL(q.url);
  if (q.method !== 'GET' || u.origin !== location.origin) return;
  if (q.mode === 'navigate') { if (u.pathname === '/') e.respondWith(page(q)); }
  else if (u.search === '?off') e.respondWith(caches.match(u.pathname).then(r => r || fetch(q)));  // gehört zur gespeicherten Seite
});
/* Die Seite vom PC. Kommt nichts (oder von Tailscale nur „502“, weil WAI Studio aus ist), dann die gespeicherte:
   ihre Dateien bekommen „?off“, damit sie zusammenpassen und nicht auch noch auf den PC warten. */
async function page(q) {
  const net = fetch(q);
  net.catch(() => {});
  try {
    const r = await Promise.race([net, new Promise((_, no) => { setTimeout(no, 3000); })]);
    if (![502, 503, 504].includes(r.status)) return r;
  } catch { /* gespeicherte Seite */ }
  const c = await caches.match('/');
  if (!c) return net;
  const h = new Headers(c.headers);
  h.delete('content-length');
  return new Response((await c.text()).replace(/(src|href)="(\/[\w-]+\.(?:js|css|png))"/g, '$1="$2?off"'), { headers: h });
}

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data.json(); } catch { /* ohne Inhalt: trotzdem etwas zeigen, das verlangt iOS */ }
  e.waitUntil(self.registration.showNotification(d.title || 'WAI Studio', { body: d.body || '', tag: d.tag || 'wai', renotify: true, icon: '/icon-192.png', data: { chat: d.chat || '' } }));
});

self.addEventListener('notificationclick', e => {
  const chat = e.notification.data?.chat || '';
  e.notification.close();
  e.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (open.length) { if (chat) open[0].postMessage({ chat }); return open[0].focus(); }
    return self.clients.openWindow(chat ? '/?chat=' + encodeURIComponent(chat) : '/');
  })());
});
