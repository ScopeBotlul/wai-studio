/* WAI Studio – Handy: zeigt Meldungen an, auch wenn die App zu ist (Server: app/webpush.py). Speichert nichts zwischen. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', e => {
  let d = {};
  try { d = e.data.json(); } catch { /* ohne Inhalt: trotzdem etwas zeigen, das verlangt iOS */ }
  e.waitUntil(self.registration.showNotification(d.title || 'WAI Studio', { body: d.body || '', tag: d.tag || 'wai', renotify: true, icon: '/icon-192.png' }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    if (open.length) return open[0].focus();
    return self.clients.openWindow('/');
  })());
});
