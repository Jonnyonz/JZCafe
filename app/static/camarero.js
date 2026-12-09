import { $, h, api, iniciar, hacer, plata } from './comun.js';

const ESTADOS = {
  borrador: ['Sin enviar', 'b-ne'],
  pendiente: ['En cocina', 'b-wn'],
  lista: ['Lista', 'b-ok'],
  entregada: ['Entregada', 'b-in'],
  anulada: ['Anulada', 'b-dg'],
};

let pedido = null; // id de la cuenta que se esta viendo; null = lista de mesas
let pintado = '';

// Si no cambio nada no se redibuja: redibujar justo durante un toque haria perder el clic.
function cambio(datos) {
  const huella = JSON.stringify(datos);
  if (huella === pintado) return false;
  pintado = huella;
  return true;
}

function mostrarMesas() {
  pedido = null;
  $('cuenta').hidden = true;
  $('mesas').hidden = false;
  $('titulo').textContent = 'Mesas';
  return hacer(refrescar);
}

async function abrirMesa(mesa) {
  await hacer(async () => {
    pedido = mesa.pedido ?? (await api(`/staff/tables/${mesa.id}/open`, 'POST')).pedido;
    $('mesas').hidden = true;
    $('cuenta').hidden = false;
    await refrescar();
  });
}

async function refrescar() {
  if (pedido === null) {
    const mesas = await api('/staff/tables');
    if (!cambio(mesas)) return;
    $('mesas').replaceChildren(...mesas.map(m =>
      h('button', { className: 'celda' + (m.pedido ? ' abierta' : ''), onclick: () => abrirMesa(m) },
        h('strong', {}, m.nombre),
        h('span', { className: 'cap' }, m.pedido ? 'Cuenta abierta' : 'Libre'))));
    if (!mesas.length) $('mesas').replaceChildren(h('p', { className: 'muted' }, 'No hay mesas cargadas.'));
    return;
  }
  const p = await api('/staff/orders/' + pedido);
  if (p.estado !== 'abierta') return mostrarMesas();
  if (!cambio(p)) return;
  $('titulo').textContent = p.mesa;
  const total = p.items.filter(i => i.estado !== 'anulada').reduce((s, i) => s + i.cantidad * i.precio_centavos, 0);
  $('total').textContent = plata(total);
  $('enviar').disabled = !p.items.some(i => i.estado === 'borrador');
  $('items').replaceChildren(...p.items.map(fila));
  if (!p.items.length) $('items').replaceChildren(h('p', { className: 'muted' }, 'La cuenta está vacía.'));
}

function fila(i) {
  const [texto, clase] = ESTADOS[i.estado];
  const accion = (nombre, ruta, clases) =>
    h('button', { className: 'btn btn-sm ' + clases, onclick: () => hacer(async () => { await api(ruta, 'POST'); await refrescar(); }) }, nombre);
  const botones = [];
  if (i.estado === 'lista') botones.push(accion('Entregar', `/staff/items/${i.id}/delivered`, 'btn-ok'));
  if (i.estado === 'borrador' || i.estado === 'pendiente') {
    botones.push(h('button', {
      className: 'btn btn-sm btn-dg-o',
      onclick: () => {
        if (confirm(`¿Anular ${i.cantidad} × ${i.nombre}?`)) {
          hacer(async () => { await api(`/staff/items/${i.id}/cancel`, 'POST'); await refrescar(); });
        }
      },
    }, 'Anular'));
  }
  return h('div', { className: 'fila' },
    h('span', { className: 'cantidad' }, i.cantidad + '×'),
    h('span', { className: 'nombre' }, i.nombre, i.notas ? h('span', { className: 'nota' }, i.notas) : ''),
    h('span', { className: 'mono' }, plata(i.cantidad * i.precio_centavos)),
    h('span', { className: 'badge ' + clase }, texto),
    ...botones);
}

async function agregar(producto) {
  await hacer(async () => {
    const cantidad = Number($('cantidad').value);
    if (!Number.isInteger(cantidad) || cantidad < 1 || cantidad > 20) throw new Error('La cantidad va de 1 a 20.');
    await api(`/staff/orders/${pedido}/items`, 'POST', { product_id: producto.id, quantity: cantidad, notes: $('nota').value.trim() });
    $('cantidad').value = 1;
    $('nota').value = '';
    await refrescar();
  });
}

function pintarMenu(productos) {
  const nodos = [];
  let categoria = null, grilla = null;
  for (const p of productos) {
    if (p.categoria !== categoria) {
      categoria = p.categoria;
      grilla = h('div', { className: 'grilla' });
      nodos.push(h('h2', {}, categoria), grilla);
    }
    grilla.append(h('button', { className: 'celda', onclick: () => agregar(p) },
      h('strong', {}, p.nombre), h('span', { className: 'mono' }, plata(p.precio_centavos))));
  }
  $('menu').replaceChildren(...nodos);
}

$('enviar').onclick = () => hacer(async () => { await api(`/staff/orders/${pedido}/send`, 'POST'); await refrescar(); });

$('cerrar').onclick = () => {
  $('dlg-total').textContent = $('total').textContent;
  $('dlg-cerrar').showModal();
};
// Se escucha el envio del formulario y no el evento close del dialogo, que no todos los navegadores embebidos disparan.
$('f-cerrar').onsubmit = e => {
  if (e.submitter?.value !== 'ok') return;
  hacer(async () => {
    await api(`/staff/orders/${pedido}/close`, 'POST', { payment_method: $('pago').value });
    await mostrarMesas();
  });
};

await iniciar(['camarero', 'admin'], () => {
  if (pedido === null) return false;
  mostrarMesas();
  return true;
});
await hacer(async () => { pintarMenu(await api('/staff/menu')); });
await mostrarMesas();
// Sin websockets: se vuelve a pedir cada 10 s para ver lo que marca cocina y lo que entra por QR.
setInterval(() => { if (!document.querySelector('dialog[open]')) refrescar().catch(() => {}); }, 10000);
