import { $, h, api, iniciar, hacer, plata, uuid, casillasDieta, etiquetasDieta, dietaGeneral, pideDetalle, config } from './comun.js';

// Se arman despues de iniciar(), cuando ya llegaron las opciones del local.
let general = null, dieta = null;

const ESTADOS = {
  pendiente: ['En cocina', 'b-wn'],
  lista: ['Lista', 'b-ok'],
  entregada: ['Entregada', 'b-in'],
  anulada: ['Anulada', 'b-dg'],
  borrador: ['Sin enviar', 'b-ne'],
};

let mesa = null;   // { id, nombre, pedido } de la mesa que se esta viendo; null = lista de mesas
let cuenta = { items: [] }; // lo ultimo que devolvio el servidor para esa mesa
let sinRed = false;
let carro = [];    // lo que se esta tomando en la mesa y todavia no se mando

// --- Cola sin conexion ---
// Cada pedido lleva un client_item_id por item: si se reenvia, el servidor no lo duplica.
// ponytail: localStorage en vez de IndexedDB. Alcanza para una cola de pocos pedidos de texto
// y se lee de forma sincronica; pasar a IndexedDB si algun dia hay que guardar cientos.
const CLAVE_COLA = 'jzcafe_cola';
let cola = [];
try { cola = JSON.parse(localStorage.getItem(CLAVE_COLA)) ?? []; } catch { /* cola ilegible: se arranca vacia */ }
const guardarCola = () => localStorage.setItem(CLAVE_COLA, JSON.stringify(cola));

function pintarCola() {
  $('cola').hidden = !cola.length;
  $('cola').textContent = (cola.length === 1 ? 'Hay 1 pedido sin enviar.' : `Hay ${cola.length} pedidos sin enviar.`)
    + ' Se mandan solos, en orden, cuando vuelva la conexión. No cierres sesión hasta entonces.';
}

let sincronizando = false;
async function sincronizar() {
  if (sincronizando) return;
  sincronizando = true;
  try {
    while (cola.length) {
      const op = cola[0];
      try {
        const r = await api(`/staff/tables/${op.mesa_id}/orders`, 'POST', {
          items: op.items.map(i => ({ client_item_id: i.client_item_id, product_id: i.product_id, quantity: i.quantity, notes: i.notes, diet: i.diet ?? [] })),
        });
        if (mesa?.id === op.mesa_id) mesa.pedido = r.pedido;
      } catch (e) {
        // Sin red, servidor caido, sesion vencida o limite de pedidos: queda en la cola y se reintenta despues.
        if (e instanceof TypeError || e.status >= 500 || e.status === 401 || e.status === 429) return;
        // Cualquier otro rechazo no se arregla reintentando (producto dado de baja, mesa desactivada).
        alert(`No se pudo enviar el pedido de ${op.mesa}: ${e.message} Volvé a cargarlo.`);
      }
      cola.shift();
      guardarCola();
    }
  } finally {
    sincronizando = false;
    pintarCola();
    if (mesa) pintarCuenta();
  }
}

// --- Vistas ---

let pintado = '';
let todas = []; // las mesas como vinieron la ultima vez: para unir y separar

// Unir esta mesa a otra (comparten cuenta y QR) o separar las que tiene unidas.
function pintarUnion() {
  const unidas = todas.filter(m => m.unida_a?.id === mesa.id);
  const destinos = todas.filter(m => m.id !== mesa.id && !m.unida_a);
  const accion = (ruta, cuerpo) => hacer(async () => { await api(ruta, 'POST', cuerpo); await mostrarMesas(); });
  const nodos = unidas.map(u => h('button', { className: 'btn btn-sm', type: 'button', onclick: () => accion(`/staff/tables/${u.id}/unmerge`) }, 'Separar ' + u.nombre));
  if (!unidas.length && !mesa.pedido && destinos.length) {
    const sel = h('select', {}, ...destinos.map(m => h('option', { value: m.id }, `${m.nombre} (${m.asientos} asientos)`)));
    sel.setAttribute('aria-label', 'Mesa a la que se une');
    nodos.push(sel, h('button', { className: 'btn btn-sm', type: 'button', onclick: () => accion(`/staff/tables/${mesa.id}/merge`, { into: Number(sel.value) }) }, 'Unir a esa mesa'));
  }
  const libres = destinos.filter(m => !m.pedido);
  if (mesa.pedido && libres.length) {
    const sel = h('select', {}, ...libres.map(m => h('option', { value: m.id }, `${m.nombre} (${m.asientos} asientos)`)));
    sel.setAttribute('aria-label', 'Mesa a la que pasa la cuenta');
    nodos.push(h('p', { className: 'cap' }, 'Pasar la cuenta a otra mesa'), sel,
      h('button', { className: 'btn btn-sm', type: 'button', onclick: () => accion(`/staff/orders/${mesa.pedido}/move`, { into: Number(sel.value) }) }, 'Pasar la cuenta'));
  }
  const titulo = unidas.length ? 'Mesas unidas a esta' : !mesa.pedido && destinos.length ? 'Unir esta mesa a otra' : '';
  $('union').replaceChildren(...(titulo ? [h('p', { className: 'cap' }, titulo)] : []), ...nodos);
}
// Si no cambio nada no se redibuja: redibujar justo durante un toque haria perder el clic.
function cambio(datos) {
  const huella = JSON.stringify(datos);
  if (huella === pintado) return false;
  pintado = huella;
  return true;
}

function mostrarMesas() {
  mesa = null;
  carro = [];
  general?.limpiar();
  $('cuenta').hidden = true;
  $('mesas').hidden = false;
  $('titulo').textContent = 'Mesas';
  return hacer(refrescar);
}

function abrirMesa(m) {
  mesa = { ...m };
  cuenta = { items: [] };
  carro = [];
  general.limpiar();
  $('mesas').hidden = true;
  $('cuenta').hidden = false;
  pintarUnion();
  pintarCuenta();
  return hacer(refrescar);
}

async function refrescar() {
  if (mesa === null) {
    const mesas = todas = await api('/staff/tables');
    if (!cambio(mesas)) return;
    $('mesas').replaceChildren(...mesas.map(m =>
      // Una mesa unida abre la cuenta de la principal: es una sola.
      h('button', { className: 'celda' + (m.pedido ? ' abierta' : ''), onclick: () => abrirMesa(m.unida_a ? mesas.find(p => p.id === m.unida_a.id) : m) },
        h('strong', {}, m.nombre),
        h('span', { className: 'mono' }, m.unida_a ? `Unida a ${m.unida_a.nombre}` : `${m.asientos} asientos${m.unidas.length ? ' · con ' + m.unidas.join(', ') : ''}`),
        h('span', { className: 'cap' }, m.pedido ? 'Cuenta abierta' : 'Libre'),
        m.reserva ? h('span', { className: 'badge b-wn' }, `Reservada ${m.reserva.hora} · ${m.reserva.nombre} (${m.reserva.personas})`) : '')));
    if (!mesas.length) $('mesas').replaceChildren(h('p', { className: 'muted' }, 'No hay mesas cargadas.'));
    return;
  }
  const deEstaMesa = mesa.id;
  try {
    // La cuenta pudo abrirse recien (pedido por QR o desde otro dispositivo).
    if (!mesa.pedido) mesa.pedido = (await api('/staff/tables')).find(m => m.id === deEstaMesa)?.pedido ?? null;
    const nueva = mesa.pedido ? await api('/staff/orders/' + mesa.pedido) : { items: [] };
    if (mesa?.id !== deEstaMesa) return; // mientras tanto se cambio de mesa
    if (nueva.estado === 'cerrada') { mesa.pedido = null; cuenta = { items: [] }; } else cuenta = nueva;
    sinRed = false;
  } catch (e) {
    if (!(e instanceof TypeError)) throw e;
    sinRed = true; // se sigue pudiendo tomar el pedido; sale por la cola
  }
  pintarCuenta();
}

function pintarCuenta() {
  const enCola = cola.filter(op => op.mesa_id === mesa.id).flatMap(op => op.items);
  if (!cambio([mesa, cuenta, carro, enCola, sinRed])) return;
  $('titulo').textContent = mesa.nombre;
  const locales = [...enCola, ...carro];
  const total = cuenta.items.filter(i => i.estado !== 'anulada').reduce((s, i) => s + i.cantidad * i.precio_centavos, 0)
    + locales.reduce((s, i) => s + i.quantity * i.precio, 0);
  $('total').textContent = plata(total);
  $('enviar').disabled = !carro.length;
  $('cerrar').disabled = !mesa.pedido || locales.length > 0 || sinRed;
  const filas = [
    ...cuenta.items.map(fila),
    ...enCola.map(i => filaLocal(i, 'Esperando conexión', 'b-dg')),
    ...carro.map(i => filaLocal(i, 'Sin enviar', 'b-ne', true)),
  ];
  if (sinRed) filas.unshift(h('p', { className: 'aviso' }, 'Sin conexión: no se ve lo que ya se pidió, pero podés seguir tomando el pedido.'));
  if (!filas.length) filas.push(h('p', { className: 'muted' }, 'La cuenta está vacía.'));
  $('items').replaceChildren(...filas);
}

const celdas = (cantidad, nombre, notas, restricciones, importe, texto, clase) => [
  h('span', { className: 'cantidad' }, cantidad + '×'),
  h('span', { className: 'nombre' }, nombre,
    restricciones?.length ? h('span', { className: 'restricciones' }, ...etiquetasDieta(restricciones)) : '',
    notas ? h('span', { className: 'nota' }, notas) : ''),
  h('span', { className: 'mono' }, plata(importe)),
  h('span', { className: 'badge ' + clase }, texto),
];

function fila(i) {
  const accion = (nombre, ruta, clases, pregunta) => h('button', {
    className: 'btn btn-sm ' + clases,
    onclick: () => {
      if (pregunta && !confirm(pregunta)) return;
      hacer(async () => { await api(ruta, 'POST'); await refrescar(); });
    },
  }, nombre);
  const botones = [];
  if (i.estado === 'lista') botones.push(accion('Entregar', `/staff/items/${i.id}/delivered`, 'btn-ok'));
  if (i.estado === 'borrador' || i.estado === 'pendiente') {
    botones.push(accion('Anular', `/staff/items/${i.id}/cancel`, 'btn-dg-o', `¿Anular ${i.cantidad} × ${i.nombre}?`));
  }
  return h('div', { className: 'fila' },
    ...celdas(i.cantidad, i.nombre, i.notas, i.dieta, i.cantidad * i.precio_centavos, ...ESTADOS[i.estado]), ...botones);
}

function filaLocal(i, texto, clase, quitable = false) {
  return h('div', { className: 'fila' },
    ...celdas(i.quantity, i.nombre, i.notes, i.diet, i.quantity * i.precio, texto, clase),
    quitable ? h('button', {
      className: 'btn btn-sm btn-dg-o',
      onclick: () => { carro = carro.filter(x => x !== i); pintarCuenta(); },
    }, 'Quitar') : '');
}

function agregar(producto) {
  const cantidad = Number($('cantidad').value);
  if (!Number.isInteger(cantidad) || cantidad < 1 || cantidad > config.max_cantidad) {
    $('error').textContent = `La cantidad va de 1 a ${config.max_cantidad}.`;
    return;
  }
  if (carro.length >= config.max_lineas) {
    $('error').textContent = `Hasta ${config.max_lineas} líneas por envío. Mandá estas a cocina y seguí.`;
    return;
  }
  const restricciones = dieta.elegidas();
  if (pideDetalle(restricciones) && !$('nota').value.trim()) {
    $('error').textContent = `Falta el detalle de ${pideDetalle(restricciones)}: escribilo en la nota para cocina.`;
    $('nota').focus();
    return;
  }
  carro.push({
    client_item_id: uuid(), product_id: producto.id, quantity: cantidad, notes: $('nota').value.trim(), diet: restricciones,
    nombre: producto.nombre, precio: producto.precio_centavos, // solo para mostrar; el precio lo fija el servidor
  });
  $('cantidad').value = 1;
  $('nota').value = '';
  dieta.limpiar();
  $('error').textContent = '';
  pintarCuenta();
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

$('enviar').onclick = () => hacer(async () => {
  // Lo marcado para todo el pedido se suma a cada item antes de mandarlo.
  const items = carro.map(i => ({ ...i, ...general.aplicar(i.diet, i.notes) }));
  const sinDetalle = items.find(i => pideDetalle(i.diet) && !i.notes);
  if (sinDetalle) throw new Error(`Falta el detalle de ${pideDetalle(sinDetalle.diet)}: escribilo en el detalle de todo el pedido.`);
  general.limpiar();
  // Primero a la cola (queda guardado en el equipo) y despues se intenta mandar: asi nunca se pierde.
  cola.push({ mesa_id: mesa.id, mesa: mesa.nombre, items });
  guardarCola();
  carro = [];
  pintarCola();
  pintarCuenta();
  await sincronizar();
  await refrescar();
});

$('cerrar').onclick = () => {
  $('dlg-total').textContent = $('total').textContent;
  $('dlg-cerrar').showModal();
};
// Se escucha el envio del formulario y no el evento close del dialogo, que no todos los navegadores embebidos disparan.
$('f-cerrar').onsubmit = e => {
  if (e.submitter?.value !== 'ok') return;
  hacer(async () => {
    const pedido = mesa.pedido;
    await api(`/staff/orders/${pedido}/close`, 'POST', { payment_method: $('pago').value });
    location.href = '/ticket.html?pedido=' + pedido;
  });
};

await iniciar(['camarero', 'admin'], () => {
  if (mesa === null) return false;
  if (carro.length && !confirm('Hay productos sin enviar en esta mesa. ¿Salir igual?')) return true;
  mostrarMesas();
  return true;
});
general = dietaGeneral($('general'));
dieta = casillasDieta();
$('dietas').replaceWith(dieta.nodo);
$('cantidad').max = config.max_cantidad;
$('pago').replaceChildren(...config.medios_de_pago.map(m => h('option', {}, m)));
navigator.serviceWorker?.register('/sw.js').catch(() => {}); // solo en HTTPS o localhost; sin el, igual funciona con conexion
pintarCola();
await hacer(async () => { pintarMenu(await api('/staff/menu')); });
await mostrarMesas();
sincronizar();
addEventListener('online', () => sincronizar().then(() => refrescar().catch(() => {})));
// Sin websockets: cada 10 s se reintenta la cola y se vuelve a pedir lo que marca cocina y lo que entra por QR.
setInterval(() => {
  if (document.querySelector('dialog[open]')) return;
  sincronizar().then(() => refrescar().catch(() => {}));
}, 10000);
