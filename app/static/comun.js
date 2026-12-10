// Comun a todas las pantallas con sesion: llamadas a la API, CSRF, volver y Esc.

export const $ = id => document.getElementById(id);

// Crea un elemento sin innerHTML: el texto que viene de la base nunca se interpreta como HTML.
export function h(tag, props = {}, ...hijos) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...hijos);
  return e;
}

// Opciones del local (Administracion, Configuracion). Llegan con la sesion o, para el cliente del QR, con el menu;
// hasta entonces valen estas, que son las mismas que trae el servidor por defecto.
export let config = {
  nombre_local: 'JZCafe', moneda: 'ARS', cocina_aviso_min: 8, cocina_demora_min: 15, max_cantidad: 20, max_lineas: 20,
  vencimiento_aviso_dias: 7, medios_de_pago: ['Efectivo', 'Tarjeta', 'Mercado Pago', 'Transferencia'],
  dietas: [{ nombre: 'Sin TACC', detalle: false }, { nombre: 'Sin azúcar', detalle: false }, { nombre: 'Alergia', detalle: true }],
};
export const usarConfig = nueva => { config = { ...config, ...nueva }; };

// `corta` saca los decimales cuando son cero ($ 9.800): para las pantallas de cliente, camarero y cocina.
export const plata = (centavos, corta = false) => (centavos / 100).toLocaleString('es-AR',
  { style: 'currency', currency: config.moneda, minimumFractionDigits: corta && centavos % 100 === 0 ? 0 : 2 });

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
    // Un dato que no pasa la validacion llega como lista: se muestra que campo y por que.
    const detalle = Array.isArray(datos.detail)
      ? datos.detail.map(d => `${d.loc?.slice(1).join(' › ') ?? ''}: ${d.msg}`).join(' · ')
      : datos.detail;
    throw Object.assign(
      new Error(typeof detalle === 'string' && detalle ? detalle : 'No se pudo completar la operación.'),
      { status: r.status });
  }
  return datos;
}

// Carga la sesion y el token CSRF. Devuelve null si no hay sesion (solo en la pagina de inicio).
export async function sesion() {
  try {
    const yo = await api('/auth/me');
    csrf = yo.csrf_token;
    usarConfig(yo.config);
    return yo;
  } catch {
    return null;
  }
}

// Iconos: solo SVG de trazo, armados con el DOM (la politica de contenido no deja nada inline).
const ICONOS = {
  inicio: 'M3 11l9-8 9 8M5 10v10h14V10',
  mesas: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  cocina: 'M12 3c1 4 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z',
  menu: 'M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 21V5M9 8h6',
  stock: 'M3 8l9-5 9 5v8l-9 5-9-5zM3 8l9 5 9-5M12 13v8',
  qr: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h2v2h-2zM18 18h2v2h-2zM18 14h2M14 18v2',
  usuarios: 'M16 20v-1a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v1M9.5 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM21 20v-1a4 4 0 0 0-3-3.9M15.5 4.2a3.5 3.5 0 0 1 0 6.6',
  reportes: 'M4 20V10M10 20V4M16 20v-7M22 20H2',
  api: 'M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 5l-3 14',
  claro: 'M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
  oscuro: 'M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z',
  salir: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9',
  lista: 'M4 6h16M4 12h16M4 18h16',
  volver: 'M19 12H5M11 6l-6 6 6 6',
  reservas: 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4M8 14h3',
  config: 'M4 6h10M18 6h2M4 12h2M10 12h10M4 18h8M16 18h4M14 4v4M6 10v4M12 16v4',
  factura: 'M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6',
  taza: 'M5 8h12v5a5 5 0 0 1-5 5h-2a5 5 0 0 1-5-5zM17 9h1.5a2.5 2.5 0 0 1 0 5H17M8 2v3M12 2v3M4 21h14',
  reloj: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2',
  mas: 'M12 5v14M5 12h14',
  menos: 'M5 12h14',
  atras: 'M15 5l-7 7 7 7',
  hecho: 'M5 12.5l4.5 4.5L19 7.5',
};
const SVG = 'http://www.w3.org/2000/svg';
export function icono(nombre) {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('class', 'ico');
  svg.setAttribute('aria-hidden', 'true');
  const trazo = document.createElementNS(SVG, 'path');
  trazo.setAttribute('d', ICONOS[nombre]);
  svg.append(trazo);
  return svg;
}

export const PANTALLAS = [
  { href: '/camarero.html', nombre: 'Mesas', icono: 'mesas', detalle: 'Tomar pedidos y cerrar cuentas', roles: ['camarero', 'admin'] },
  { href: '/cocina.html', nombre: 'Cocina', icono: 'cocina', detalle: 'Comandas pendientes', roles: ['cocina', 'admin'] },
  { href: '/reservas.html', nombre: 'Reservas', icono: 'reservas', detalle: 'Agenda del día y mesas reservadas', roles: ['camarero', 'admin'] },
  { href: '/admin.html', nombre: 'Administración', icono: 'menu', detalle: 'Menú, stock, mesas, usuarios, reportes y configuración', roles: ['admin'] },
];
// Secciones de administracion: cada una es una pestaña de admin.html, que se elige con la parte #... de la direccion.
// Restricciones alimentarias de un item: la lista es una opcion del local y viaja por nombre.
export const etiquetasDieta = (lista = []) => lista.map(d => h('span', { className: 'badge b-dg' }, d));
// La primera restriccion de la lista que exige aclaracion (por ejemplo, a que es la alergia), o undefined.
export const pideDetalle = lista => lista.find(d => config.dietas.find(x => x.nombre === d)?.detalle);

// Casillas para marcar las restricciones de un item. `elegidas()` devuelve los nombres tildados.
// Se arma con las opciones ya cargadas: llamarla despues de iniciar() o de recibir el menu.
export function casillasDieta() {
  const casillas = config.dietas.map(d => [d.nombre, h('input', { type: 'checkbox' }), d.nombre]);
  const nodo = h('div', { className: 'dietas' }, ...casillas.map(([, c, nombre]) => h('label', {}, c, nombre)));
  nodo.setAttribute('role', 'group');
  nodo.setAttribute('aria-label', 'Restricciones alimentarias');
  return {
    nodo,
    elegidas: () => casillas.filter(([, c]) => c.checked).map(([clave]) => clave),
    limpiar: () => casillas.forEach(([, c]) => { c.checked = false; }),
    marcar: lista => casillas.forEach(([clave, c]) => { c.checked = lista.includes(clave); }),
  };
}

// Bloque "para todo el pedido": lo que se marque ahi se suma a cada item al enviar.
// Se sigue guardando por item; cocina lo junta en un cartel cuando toda la comanda lo comparte.
export function dietaGeneral(contenedor) {
  const casillas = casillasDieta();
  const conDetalle = config.dietas.filter(d => d.detalle).map(d => d.nombre.toLowerCase());
  const detalle = h('input', { maxLength: 120, placeholder: conDetalle.length ? `Detalle (obligatorio si es ${conDetalle.join(' o ')})` : 'Detalle (opcional)' });
  detalle.setAttribute('aria-label', 'Detalle de la restricción para todo el pedido');
  contenedor.replaceChildren(h('p', { className: 'cap' }, 'Restricción para todo el pedido'), casillas.nodo, detalle);
  contenedor.hidden = !config.dietas.length;
  return {
    aplicar(dieta, nota) {
      const d = detalle.value.trim();
      return {
        diet: [...new Set([...dieta, ...casillas.elegidas()])],
        notes: (d && !nota.includes(d) ? [nota, d].filter(Boolean).join(' · ') : nota).slice(0, 200),
      };
    },
    limpiar() { casillas.limpiar(); detalle.value = ''; },
  };
}

export const SECCIONES = [
  ['menu', 'Menú', 'menu'], ['stock', 'Stock', 'stock'], ['mesas', 'Mesas y QR', 'qr'],
  ['usuarios', 'Usuarios', 'usuarios'], ['reportes', 'Reportes', 'reportes'], ['api', 'API', 'api'], ['config', 'Configuración', 'config'],
];
const ROLES = { admin: 'Administrador', camarero: 'Camarero', cocina: 'Cocina' };

async function salir() {
  await api('/auth/logout', 'POST').catch(() => {});
  // Lo que guardo el service worker (sw.js) era de esta sesion: no queda para el proximo que use el equipo.
  await window.caches?.delete('jzcafe-v1');
  location.replace('/');
}

// Marco de la Suite: barra lateral oscura con la navegacion del rol, usuario, tema y cierre de sesion.
// En el celular la barra lateral es un cajon que abre el boton de menu del encabezado.
export function marco(yo) {
  const enlace = (href, nombre, ico) => h('a', { className: 'item', href }, icono(ico), nombre);
  const nav = [h('p', { className: 'grupo' }, 'Operación'), enlace('/', 'Inicio', 'inicio'),
    ...PANTALLAS.filter(p => p.roles.includes(yo.rol) && p.href !== '/admin.html').map(p => enlace(p.href, p.nombre, p.icono))];
  if (yo.rol === 'admin') {
    nav.push(h('p', { className: 'grupo' }, 'Administración'),
      ...SECCIONES.map(([id, nombre, ico]) => enlace('/admin.html#' + id, nombre, ico)));
    // Con JZBill conectado: sus pantallas (razon social, certificados de ARCA, comprobantes) se ven adentro de JZCafe.
    if (config.facturacion_pantallas) nav.push(enlace('/facturacion/', 'Facturación', 'factura'));
  }
  // Reservas sin confirmar: el numero al lado de Reservas, para que no venzan sin que nadie las vea.
  if (yo.rol !== 'cocina') {
    api('/staff/reservations/pending').then(p => {
      const item = nav.find(n => n.getAttribute?.('href') === '/reservas.html');
      if (p.length && item) item.append(h('span', { className: 'badge b-wn cuenta', title: 'Reservas sin confirmar' }, String(p.length)));
    }).catch(() => {});
  }
  const tema = h('button', { className: 'item', type: 'button' });
  const pintarTema = () => {
    const oscuro = document.documentElement.dataset.theme === 'dark';
    tema.replaceChildren(icono(oscuro ? 'claro' : 'oscuro'), oscuro ? 'Tema claro' : 'Tema oscuro');
  };
  tema.onclick = () => {
    const nuevo = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = nuevo;
    localStorage.setItem('jz_theme', nuevo);
    pintarTema();
  };
  pintarTema();
  const cerrar = () => document.body.classList.remove('menu-abierto');
  const lateral = h('aside', { className: 'lateral' },
    h('div', { className: 'marca' },
      h('span', { className: 'logo' }, icono('taza')),
      h('div', {}, h('strong', {}, config.nombre_local), h('span', {}, 'JZCafe'))),
    h('nav', {}, ...nav),
    h('div', { className: 'lateral-pie' },
      h('div', { className: 'usuario' },
        h('span', { className: 'avatar' }, yo.usuario.slice(0, 2)),
        h('div', {}, h('strong', {}, yo.usuario), h('span', { className: 'mono' }, ROLES[yo.rol]))),
      tema,
      h('button', { className: 'item', type: 'button', onclick: salir }, icono('salir'), 'Cerrar sesión')));
  lateral.setAttribute('aria-label', 'Navegación');
  const activo = () => {
    const aca = location.pathname + (location.pathname === '/admin.html' ? (location.hash || '#menu') : '');
    for (const a of lateral.querySelectorAll('a.item')) {
      const destino = new URL(a.href);
      a.classList.toggle('activo', destino.pathname + destino.hash === aca
        || (location.pathname === '/ticket.html' && destino.pathname === '/camarero.html'));
    }
    cerrar();
  };
  activo();
  addEventListener('hashchange', activo);
  const boton = h('button', { className: 'menu-btn', type: 'button', onclick: () => document.body.classList.add('menu-abierto') }, icono('lista'));
  boton.setAttribute('aria-label', 'Abrir el menú');
  document.querySelector('.barra').prepend(boton);
  document.body.prepend(lateral, h('div', { className: 'velo', onclick: cerrar }));
  document.body.classList.add('con-lateral');
}

// Arranque de una pantalla interna: exige uno de los roles, arma el marco, Volver y Esc.
// `volver` devuelve true si resolvio la vuelta adentro de la pantalla; si no, se va al inicio.
// Camarero y cocina traen su propio marco: pasan `conMarco` en false.
export async function iniciar(roles, volver = () => false, conMarco = true) {
  const yo = await sesion();
  if (!yo || !roles.includes(yo.rol)) {
    location.replace('/');
    return new Promise(() => {});
  }
  if (conMarco) marco(yo);
  const atras = () => { if (!volver()) location.href = '/'; };
  const enlace = document.querySelector('.volver');
  enlace.replaceChildren(icono('volver'), h('span', {}, 'Volver'));
  enlace.setAttribute('aria-label', 'Volver');
  enlace.onclick = e => { e.preventDefault(); atras(); };
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    // Un dialogo abierto se cierra solo con Esc; con el cajon del menu abierto, Esc lo cierra. En ninguno se navega.
    if (document.querySelector('dialog[open]')) return;
    if (document.body.classList.contains('menu-abierto')) document.body.classList.remove('menu-abierto');
    else atras();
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
