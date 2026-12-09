// Pantalla del cliente: /m/<token del QR>. Sin sesion: el token identifica la mesa.
import { $, h, api, hacer, plata, uuid, casillasDieta, dietaGeneral, pideDetalle, usarConfig, config } from './comun.js';

const base = '/public/tables/' + encodeURIComponent(location.pathname.split('/')[2] ?? '');
const ESTADOS = { pendiente: ['En preparación', 'b-wn'], lista: ['Lista', 'b-ok'], entregada: ['Entregada', 'b-in'] };

let general = null; // bloque de restriccion para todo el pedido; se arma cuando llegan las opciones con el menu
let categorias = [];
// id de producto -> { uid, cantidad, precio, nota }. El uid viaja como client_item_id:
// si el envio se corta y se reintenta, el servidor no duplica el item.
const carro = new Map();

function pie() {
  let total = 0;
  for (const c of carro.values()) total += c.cantidad * c.precio;
  $('total').textContent = plata(total);
  $('pie').hidden = carro.size === 0;
}

function producto(p) {
  const cantidad = h('span', { className: 'cantidad' }, '0');
  const nota = h('input', { maxLength: 200, placeholder: 'Aclaración (opcional)', hidden: true });
  nota.setAttribute('aria-label', 'Aclaración para ' + p.nombre);
  const dieta = casillasDieta();
  dieta.nodo.hidden = true;
  const cambiar = delta => {
    const n = Math.max(0, Math.min(config.max_cantidad, (carro.get(p.id)?.cantidad ?? 0) + delta));
    if (n && !carro.has(p.id) && carro.size >= config.max_lineas) {
      $('error').textContent = `Hasta ${config.max_lineas} productos distintos por pedido.`;
      return;
    }
    if (n) carro.set(p.id, { uid: carro.get(p.id)?.uid ?? uuid(), cantidad: n, precio: p.precio_centavos, nota, dieta, nombre: p.nombre });
    else carro.delete(p.id);
    cantidad.textContent = n;
    nota.hidden = dieta.nodo.hidden = !n;
    if (!n) dieta.limpiar();
    pie();
  };
  const boton = (texto, delta, nombre) => {
    const b = h('button', { className: 'btn paso', onclick: () => cambiar(delta) }, texto);
    b.setAttribute('aria-label', `${nombre} ${p.nombre}`);
    return b;
  };
  return h('div', { className: 'fila' },
    p.foto ? h('img', { className: 'foto', src: p.foto, alt: '', loading: 'lazy' }) : '',
    h('span', { className: 'nombre' },
      h('strong', {}, p.nombre),
      p.descripcion ? h('span', { className: 'muted desc' }, p.descripcion) : '',
      h('span', { className: 'mono' }, plata(p.precio_centavos))),
    h('span', { className: 'pasos' }, boton('−', -1, 'Quitar'), cantidad, boton('+', 1, 'Agregar')),
    dieta.nodo, nota);
}

function pintarMenu() {
  carro.clear();
  $('menu').replaceChildren(...categorias.flatMap(c =>
    [h('h2', {}, c.nombre), h('div', { className: 'tarjeta' }, ...c.productos.map(producto))]));
  pie();
}

let pintado = '';
async function verEstado() {
  const { items } = await api(base + '/order');
  const huella = JSON.stringify(items);
  if (huella === pintado) return;
  pintado = huella;
  $('pedido').hidden = !items.length;
  $('estado').replaceChildren(...items.map(i => {
    const [texto, clase] = ESTADOS[i.estado] ?? [i.estado, 'b-ne'];
    return h('div', { className: 'fila' },
      h('span', { className: 'cantidad' }, i.cantidad + '×'),
      h('span', { className: 'nombre' }, i.nombre),
      h('span', { className: 'badge ' + clase }, texto));
  }));
}

$('enviar').onclick = () => {
  const items = [...carro].map(([id, c]) => ({
    client_item_id: c.uid, product_id: id, quantity: c.cantidad, nombre: c.nombre,
    ...general.aplicar(c.dieta.elegidas(), c.nota.value.trim()),
  }));
  const sinDetalle = items.find(i => pideDetalle(i.diet) && !i.notes);
  if (sinDetalle) {
    $('error').textContent = `Falta el detalle de ${pideDetalle(sinDetalle.diet)}: escribilo en el detalle de todo el pedido o en la aclaración de ${sinDetalle.nombre}.`;
    scrollTo(0, 0);
    return;
  }
  $('error').textContent = '';
  if (!confirm(`¿Enviar el pedido por ${$('total').textContent}?`)) return;
  $('enviar').disabled = true;
  hacer(async () => {
    try {
      await api(base + '/orders', 'POST', { items: items.map(({ nombre, ...i }) => i) });
    } finally {
      $('enviar').disabled = false;
    }
    general.limpiar();
    pintarMenu(); // vacia el carro; si fallo, no se llega aca y el carro queda para reintentar
    await verEstado();
    scrollTo(0, 0);
  });
};

try {
  const menu = await api(base + '/menu');
  $('mesa').textContent = menu.mesa;
  categorias = menu.categorias;
  usarConfig(menu.config);
  $('local').textContent = config.nombre_local;
  $('general').hidden = false;
  general = dietaGeneral($('general'));
  pintarMenu();
  await verEstado();
  // Sin websockets: el estado del pedido se vuelve a pedir cada 10 s.
  setInterval(() => verEstado().catch(() => {}), 10000);
} catch (e) {
  // fetch tira TypeError cuando no hay red: no es culpa del QR.
  $('error').textContent = e instanceof TypeError
    ? 'No hay conexión. Revisá el wifi del local y volvé a cargar.'
    : 'Este código QR no es válido. Pedile uno nuevo al personal.';
}
