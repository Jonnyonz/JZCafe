// Pantalla del cliente: /m/<token del QR>. Sin sesion: el token identifica la mesa.
import { $, h, api, hacer, plata, uuid, casillasDieta, dietaGeneral, pideDetalle, usarConfig, config, icono } from './comun.js';

const base = '/public/tables/' + encodeURIComponent(location.pathname.split('/')[2] ?? '');
const ESTADOS = { pendiente: ['En preparación', 'b-wn'], lista: ['Listo', 'b-ok'], entregada: ['Entregado', 'b-ne'] };
const precio = centavos => plata(centavos, true);
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

let general = null; // bloque de restriccion para todo el pedido; se arma cuando llegan las opciones con el menu
let categorias = [];
// id de producto -> { uid, cantidad, precio, nombre, nota, dieta }. El uid viaja como client_item_id:
// si el envio se corta y se reintenta, el servidor no duplica el item.
const carro = new Map();
const productos = new Map(); // id -> producto
const botones = new Map();   // id -> boton "+" del menu, para mostrarle la cantidad pedida

// --- Vistas: el menu, un producto y el pedido. Van en la direccion (#...) para que el boton Atras del telefono vuelva.
let abierto = null; // producto que se esta viendo
let altura = 0;     // donde estaba el menu al salir, para volver al mismo lugar
const vista = () => (location.hash === '#producto' && abierto ? 'producto' : location.hash === '#pedido' && carro.size ? 'carrito' : 'menu');
function ir(hash) {
  if (vista() === 'menu') altura = scrollY;
  location.hash = hash;
}
const volver = () => { if (vista() !== 'menu') history.back(); };
function mostrar() {
  const v = vista();
  for (const x of ['menu', 'producto', 'carrito']) $('v-' + x).hidden = x !== v;
  if (v === 'carrito') pintarCarro();
  pie();
  scrollTo(0, v === 'menu' ? altura : 0);
}

function totales() {
  let total = 0, unidades = 0;
  for (const c of carro.values()) { total += c.cantidad * c.precio; unidades += c.cantidad; }
  return { total, unidades };
}

function pie() {
  const { total, unidades } = totales();
  $('cant').textContent = unidades;
  $('total').textContent = precio(total);
  $('pie').hidden = !unidades;
  for (const [id, boton] of botones) {
    boton.querySelector('.n')?.remove();
    if (carro.has(id)) boton.append(h('span', { className: 'n' }, String(carro.get(id).cantidad)));
  }
}

// Deja `cantidad` unidades del producto en el pedido (0 lo saca). Devuelve false si no entra una linea mas.
function poner(p, cantidad, nota, dieta) {
  const previa = carro.get(p.id);
  if (cantidad > 0 && !previa && carro.size >= config.max_lineas) {
    $('error').textContent = `Hasta ${config.max_lineas} productos distintos por pedido.`;
    scrollTo(0, 0);
    return false;
  }
  if (cantidad <= 0) carro.delete(p.id);
  else carro.set(p.id, {
    uid: previa?.uid ?? uuid(), cantidad: Math.min(cantidad, config.max_cantidad), precio: p.precio_centavos, nombre: p.nombre,
    nota: nota ?? previa?.nota ?? '', dieta: dieta ?? previa?.dieta ?? [],
  });
  $('error').textContent = '';
  pie();
  return true;
}

function producto(p) {
  const mas = h('button', { className: 'mas', type: 'button', onclick: () => poner(p, (carro.get(p.id)?.cantidad ?? 0) + 1) }, icono('mas'));
  mas.setAttribute('aria-label', 'Agregar ' + p.nombre);
  botones.set(p.id, mas);
  return h('article', { className: 'prod' },
    p.foto ? h('img', { className: 'prod-foto', src: p.foto, alt: '', loading: 'lazy' }) : h('span', { className: 'prod-foto' }),
    h('button', { className: 'prod-info', type: 'button', onclick: () => abrir(p) },
      h('strong', {}, p.nombre),
      p.descripcion ? h('span', { className: 'desc' }, p.descripcion) : '',
      h('span', { className: 'precio' }, precio(p.precio_centavos))),
    mas);
}

// --- Menu con las categorias arriba ---
let titulos = []; // [titulo de la categoria, su pildora]
function pintarMenu() {
  botones.clear();
  titulos = categorias.map(c => {
    const titulo = h('h2', { className: 't-cat' }, c.nombre);
    return [titulo, h('button', { className: 'pildora', type: 'button', onclick: () => titulo.scrollIntoView({ behavior: 'smooth' }) }, c.nombre)];
  });
  $('cats').replaceChildren(...titulos.map(([, pildora]) => pildora));
  $('menu').replaceChildren(...categorias.flatMap((c, n) => [titulos[n][0], ...c.productos.map(producto)]));
  marcarCategoria();
}
// La categoria activa es la ultima cuyo titulo ya paso por debajo de la fila de pildoras.
function marcarCategoria() {
  if (vista() !== 'menu' || !titulos.length) return;
  const activa = titulos.findLast(([titulo]) => titulo.getBoundingClientRect().top < 90) ?? titulos[0];
  for (const par of titulos) {
    const es = par === activa;
    if (es && !par[1].classList.contains('activa')) par[1].scrollIntoView({ block: 'nearest', inline: 'nearest' });
    par[1].classList.toggle('activa', es);
  }
}
addEventListener('scroll', marcarCategoria, { passive: true });

// --- Detalle de un producto: restricciones, aclaracion y cantidad ---
let dieta = null, cantidad = 1;
function abrir(p) {
  const linea = carro.get(p.id);
  abierto = p;
  cantidad = linea?.cantidad ?? 1;
  $('d-foto').replaceChildren(...(p.foto ? [h('img', { src: p.foto, alt: '' })] : []));
  $('d-nombre').textContent = p.nombre;
  $('d-precio').textContent = precio(p.precio_centavos);
  $('d-desc').textContent = p.descripcion;
  dieta = casillasDieta();
  dieta.marcar(linea?.dieta ?? []);
  $('d-dietas').replaceChildren(dieta.nodo);
  $('d-restr').hidden = !config.dietas.length;
  $('d-nota').value = linea?.nota ?? '';
  $('d-txt').textContent = linea ? 'Guardar' : 'Agregar';
  pintarCantidad();
  ir('#producto');
}
function pintarCantidad() {
  $('d-cant').textContent = cantidad;
  $('d-total').textContent = precio(cantidad * abierto.precio_centavos);
}
$('d-menos').onclick = () => { cantidad = Math.max(1, cantidad - 1); pintarCantidad(); };
$('d-mas').onclick = () => { cantidad = Math.min(config.max_cantidad, cantidad + 1); pintarCantidad(); };
$('d-agregar').onclick = () => { if (poner(abierto, cantidad, $('d-nota').value.trim(), dieta.elegidas())) history.back(); };

// --- El pedido antes de enviarlo ---
function pintarCarro() {
  $('c-lineas').replaceChildren(...[...carro].map(([id, c]) => {
    const p = productos.get(id);
    const paso = (dibujo, delta, nombre) => {
      const b = h('button', {
        type: 'button',
        onclick: () => {
          poner(p, carro.get(id).cantidad + delta);
          if (carro.size) pintarCarro(); else history.back(); // sin nada que enviar se vuelve al menu
        },
      }, icono(dibujo));
      b.setAttribute('aria-label', `${nombre} ${c.nombre}`);
      return b;
    };
    return h('div', { className: 'linea' },
      h('button', { className: 'prod-info', type: 'button', onclick: () => abrir(p) },
        h('strong', {}, c.nombre),
        h('span', { className: 'desc' }, [...c.dieta, c.nota].filter(Boolean).join(' · ') || 'Tocá para aclarar algo'),
        h('span', { className: 'precio' }, precio(c.cantidad * c.precio))),
      h('span', { className: 'pasos' }, paso('menos', -1, 'Quitar'), h('span', {}, String(c.cantidad)), paso('mas', 1, 'Agregar')));
  }));
  $('e-total').textContent = precio(totales().total);
}

// --- Lo que ya se pidio: aviso arriba y detalle abajo ---
let pintado = '';
async function verEstado() {
  const { items } = await api(base + '/order');
  const huella = JSON.stringify(items);
  if (huella === pintado) return;
  pintado = huella;
  const suma = estado => items.filter(i => i.estado === estado).reduce((s, i) => s + i.cantidad, 0);
  const listos = suma('lista'), enCocina = suma('pendiente');
  $('aviso').hidden = !listos && !enCocina;
  $('aviso').classList.toggle('listo', listos > 0);
  $('aviso-t').textContent = listos ? plural(listos, 'producto listo', 'productos listos') : plural(enCocina, 'producto en preparación', 'productos en preparación');
  $('aviso-d').textContent = listos ? 'Ya te lo llevamos a la mesa' : 'Te avisamos acá cuando estén listos';
  $('pedido').hidden = !items.length;
  $('estado').replaceChildren(...items.map(i => {
    const [texto, clase] = ESTADOS[i.estado] ?? [i.estado, 'b-ne'];
    return h('div', { className: 'it' }, h('div', { className: 'it-fila' },
      h('span', { className: 'cant' }, i.cantidad + '×'),
      h('span', { className: 'nom' }, i.nombre),
      h('span', { className: 'badge ' + clase }, texto)));
  }));
}

$('enviar').onclick = () => {
  const items = [...carro].map(([id, c]) => ({
    client_item_id: c.uid, product_id: id, quantity: c.cantidad, nombre: c.nombre,
    ...general.aplicar(c.dieta, c.nota),
  }));
  const sinDetalle = items.find(i => pideDetalle(i.diet) && !i.notes);
  if (sinDetalle) {
    $('error').textContent = `Falta el detalle de ${pideDetalle(sinDetalle.diet)}: escribilo en el detalle de todo el pedido o en la aclaración de ${sinDetalle.nombre}.`;
    scrollTo(0, 0);
    return;
  }
  $('enviar').disabled = true;
  hacer(async () => {
    try {
      await api(base + '/orders', 'POST', { items: items.map(({ nombre, ...i }) => i) });
    } finally {
      $('enviar').disabled = false;
    }
    // Si fallo no se llega aca: el pedido queda armado para reintentar.
    general.limpiar();
    carro.clear();
    await verEstado();
    altura = 0; // de vuelta en el menu, arriba, donde esta el aviso del pedido
    history.back();
  });
};

$('ver').onclick = () => ir('#pedido');
$('aviso').onclick = () => $('pedido').scrollIntoView({ behavior: 'smooth' });
for (const id of ['d-volver', 'c-volver']) {
  $(id).append(icono('atras'));
  $(id).onclick = volver;
}
$('d-menos').append(icono('menos'));
$('d-mas').append(icono('mas'));
addEventListener('hashchange', mostrar);
addEventListener('keydown', e => { if (e.key === 'Escape') volver(); });

try {
  const menu = await api(base + '/menu');
  categorias = menu.categorias;
  for (const c of categorias) for (const p of c.productos) productos.set(p.id, p);
  usarConfig(menu.config);
  $('local-mesa').textContent = `${config.nombre_local} · ${menu.mesa}`;
  general = dietaGeneral($('general'));
  pintarMenu();
  mostrar();
  await verEstado();
  // Sin websockets: el estado del pedido se vuelve a pedir cada 10 s.
  setInterval(() => verEstado().catch(() => {}), 10000);
} catch (e) {
  // fetch tira TypeError cuando no hay red: no es culpa del QR.
  $('error').textContent = e instanceof TypeError
    ? 'No hay conexión. Revisá el wifi del local y volvé a cargar.'
    : 'Este código QR no es válido. Pedile uno nuevo al personal.';
}
