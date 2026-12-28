/*
 * Service worker di Soldino: solo notifiche push (ADR 0028).
 *
 * Niente cache delle pagine: l'app resta online come prima. Il server manda
 * {title, body, url, tag}; la notifica apre (o porta davanti) l'app su url.
 * File servito cosi' com'e' da public/: niente build, niente import.
 */

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : '' }
  }
  event.waitUntil(
    self.registration.showNotification(data.title || 'Soldino', {
      body: data.body || '',
      icon: '/icon-192.png',
      badge: '/favicon-32.png',
      tag: data.tag || undefined,
      // Con lo stesso tag la notifica nuova sostituisce la vecchia: si
      // riavvisa comunque, e' un promemoria diverso.
      renotify: Boolean(data.tag),
      data: { url: data.url || '/' },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = new URL(event.notification.data?.url || '/', self.location.origin).href
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
          return client.focus().then((focused) => focused?.navigate?.(url) ?? focused)
        }
      }
      return self.clients.openWindow(url)
    }),
  )
})
