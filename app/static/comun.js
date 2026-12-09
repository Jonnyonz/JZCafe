// Comun a todas las pantallas con sesion: llamadas a la API, CSRF, volver y Esc.

export const $ = id => document.getElementById(id);

// Crea un elemento sin innerHTML: el texto que viene de la base nunca se interpreta como HTML.
export function h(tag, props = {}, ...hijos) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...hijos);
  return e;
}

export const plata = centavos =>
  (centavos / 100).toLocaleString('es-AR', { style: 'currency', currency: 'ARS' });

// crypto.randomUUID solo existe en HTTPS; en la red local por HTTP se arma con getRandomValues.
export function uuid() {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const x = [...b].map(n => n.toString(16).padStart(2, '0')).join('');
  return `${x.slice(0, 8)}-${x.slice(8, 12)}-${x.slice(12, 16)}-${x.slice(16, 20)}-${x.slice(20)}`;
}

let csrf = '';

export async function api(ruta, metodo = 'GET', cuerpo) {
  const opciones = { method: metodo, headers: {} };
  if (metodo !== 'GET') opciones.headers['X-CSRF-Token'] = csrf;
  if (cuerpo instanceof Blob) {
    opciones.body = cuerpo; // archivo tal cual (foto de producto)
  } else if (cuerpo !== undefined) {
    opciones.headers['Content-Type'] = 'application/json';
    opciones.body = JSON.stringify(cuerpo);
  }
  const r = await fetch('/api' + ruta, opciones);
  if (r.status === 401 && ruta !== '/auth/login') {
    if (location.pathname !== '/') location.replace('/');
    throw Object.assign(new Error('Sesión requerida.'), { status: 401 });
  }
  const datos = await r.json().catch(() => ({}));
  if (!r.ok) {
    // El codigo HTTP viaja en el error: la cola sin conexion lo usa para saber si conviene reintentar.
    throw Object.assign(
      new Error(typeof datos.detail === 'string' ? datos.detail : 'No se pudo completar la operación.'),
      { status: r.status });
  }
  return datos;
}

// Carga la sesion y el token CSRF. Devuelve null si no hay sesion (solo en la pagina de inicio).
export async function sesion() {
  try {
    const yo = await api('/auth/me');
    csrf = yo.csrf_token;
    return yo;
  } catch {
    return null;
  }
}

export const PANTALLAS = [
  { href: '/camarero.html', nombre: 'Mesas', roles: ['camarero', 'admin'] },
  { href: '/cocina.html', nombre: 'Cocina', roles: ['cocina', 'admin'] },
  { href: '/admin.html', nombre: 'Administración', roles: ['admin'] },
];

// Arranque de una pantalla interna: exige uno de los roles, arma Salir, Volver y Esc.
// `volver` devuelve true si resolvio la vuelta adentro de la pantalla; si no, se va al inicio.
export async function iniciar(roles, volver = () => false) {
  const yo = await sesion();
  if (!yo || !roles.includes(yo.rol)) {
    location.replace('/');
    return new Promise(() => {});
  }
  $('quien').textContent = yo.usuario;
  $('salir').onclick = async () => {
    await api('/auth/logout', 'POST').catch(() => {});
    // Lo que guardo el service worker (sw.js) era de esta sesion: no queda para el proximo que use el equipo.
    await window.caches?.delete('jzcafe-v1');
    location.replace('/');
  };
  const atras = () => { if (!volver()) location.href = '/'; };
  document.querySelector('.volver').onclick = e => { e.preventDefault(); atras(); };
  document.addEventListener('keydown', e => {
    // Un dialogo abierto se cierra solo con Esc: ahi no se navega.
    if (e.key === 'Escape' && !document.querySelector('dialog[open]')) atras();
  });
  return yo;
}

// Ejecuta una accion y muestra el error en #error en vez de dejarlo en la consola.
export async function hacer(fn) {
  try {
    await fn();
    $('error').textContent = '';
  } catch (e) {
    // fetch tira TypeError cuando no hay red.
    $('error').textContent = e instanceof TypeError ? 'Sin conexión. Probá de nuevo.' : e.message;
  }
}
