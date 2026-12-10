// Respaldo sin conexion para la pantalla del camarero.
// Siempre se intenta la red primero; el cache solo se usa cuando la red falla.
const CACHE = 'jzcafe-v1'; // el mismo nombre se borra al salir (comun.js)
const API_SIN_CONEXION = ['/api/auth/me', '/api/staff/tables', '/api/staff/menu'];

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api/') && !API_SIN_CONEXION.includes(url.pathname)) return;
  // Las paginas de mesa llevan el token del QR en la direccion: no se guardan.
  if (url.pathname.startsWith('/m/')) return;
  // Las pantallas de JZBill (facturacion) traen datos fiscales: nunca se guardan.
  if (url.pathname.startsWith('/facturacion')) return;
  // 'no-cache' obliga a revalidar con el servidor: sin eso, una copia vieja que el navegador todavia
  // considere vigente (por ejemplo, guardada por un proxy que le puso vencimiento) se serviria como buena.
  e.respondWith(
    fetch(e.request, { cache: 'no-cache' }).then(r => {
      if (r.ok) {
        const copia = r.clone();
        caches.open(CACHE).then(c => c.put(e.request, copia));
      }
      return r;
    }).catch(() => caches.match(e.request).then(r => r ?? Response.error())),
  );
});
