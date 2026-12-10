import { $, h, api, iniciar, hacer, plata, uuid, casillasDieta, dietaGeneral, pideDetalle, config, icono, PANTALLAS } from './comun.js';

const precio = centavos => plata(centavos, true);
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

// Se arman despues de iniciar(), cuando ya llegaron las opciones del local.
let general = null, dieta = null;

const ESTADOS = {
  pendiente: ['En cocina', 'b-wn'],
  lista: ['Listo', 'b-ok'],
  entregada: ['Entregado', 'b-ne'],
  anulada: ['Anulado', 'b-dg'],
  borrador: ['Sin enviar', 'b-ne'],
};

let mesa = null;            // la mesa elegida, como vino del servidor; null = ninguna
let cuenta = { items: [] }; // la cuenta de esa mesa
let cuentas = new Map();    // pedido -> cuenta, de todas las mesas abiertas: de ahi sale el estado de cada tarjeta
let todas = [];             // las mesas como vinieron la ultima vez
let sinRed = false;
let carro = [];             // lo que se esta tomando en la mesa y todavia no se mando
let enCarta = false;        // se esta eligiendo que agregar
let soloListos = false;     // filtro: solo las mesas con platos listos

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
    pintarCuenta();
  }
}

// --- Vistas ---
// En la tablet se ven a la vez las mesas (o la carta) y la cuenta. En el telefono, de a una: lo resuelve app.css
// con estas dos clases del <body>.
function vistas() {
  document.body.classList.toggle('ver-cuenta', !!mesa);
  document.body.classList.toggle('ver-carta', enCarta);
  $('v-mesas').hidden = enCarta;
  $('v-carta').hidden = !enCarta;
  $('p-vacio').hidden = !!mesa;
  $('p-cuenta').hidden = $('p-pie').hidden = !mesa;
}

// Si no cambio nada no se redibuja: redibujar justo durante un toque haria perder el clic.
const pintado = new Map();
function cambio(que, datos) {
  const huella = JSON.stringify(datos);
  if (pintado.get(que) === huella) return false;
  pintado.set(que, huella);
  return true;
}

function soltarMesa() {
  mesa = null;
  carro = [];
  enCarta = false;
  general?.limpiar();
  vistas();
  pintarMesas();
}

function abrirMesa(m) {
  if (mesa?.id === m.id) return;
  if (carro.length && !confirm('Hay productos sin enviar en esta mesa. ¿Cambiar de mesa igual?')) return;
  mesa = { ...m };
  cuenta = cuentas.get(m.pedido) ?? { items: [] };
  carro = [];
  enCarta = false;
  general.limpiar();
  vistas();
  pintarMesas();
  pintarCuenta();
  pintarUnion();
  return hacer(refrescar);
}

// "Mesa 2 + 3": la principal muestra las que tiene unidas, sin repetir la palabra.
function nombreMesa(m) {
  const palabra = m.nombre.split(' ')[0] + ' ';
  return [m.nombre, ...m.unidas.map(u => (u.startsWith(palabra) && u.length > palabra.length ? u.slice(palabra.length) : u))].join(' + ');
}

// El estado de la tarjeta sale de los items de la cuenta: listo le gana a en cocina.
function estadoMesa(m) {
  const c = cuentas.get(m.pedido);
  if (c) {
    const vivos = c.items.filter(i => i.estado !== 'anulada');
    const suma = estado => vivos.filter(i => i.estado === estado).reduce((s, i) => s + i.cantidad, 0);
    const total = vivos.reduce((s, i) => s + i.cantidad * i.precio_centavos, 0);
    const listos = suma('lista'), enCocina = suma('pendiente'), sinEnviar = suma('borrador');
    if (listos) return { clase: 'e-listo', texto: 'Listo para servir', info: plural(listos, 'plato para llevar', 'platos para llevar'), total, listos };
    if (enCocina) return { clase: 'e-cocina', texto: 'En cocina', info: `${enCocina} en preparación`, total };
    return { clase: '', texto: 'Cuenta abierta', info: sinEnviar ? `${sinEnviar} sin enviar` : vivos.length ? 'Todo entregado' : 'Sin productos', total };
  }
  if (m.pedido) return { clase: '', texto: 'Cuenta abierta', info: 'Sin conexión' };
  if (m.reserva) return { clase: '', texto: `Reservada ${m.reserva.hora}`, info: `${m.reserva.nombre} · ${plural(m.reserva.personas, 'persona', 'personas')}` };
  return { clase: '', texto: 'Libre', info: 'Disponible' };
}

function pintarMesas() {
  // Una mesa unida no tiene tarjeta propia: es parte de la principal.
  const tarjetas = todas.filter(m => !m.unida_a).map(m => [m, estadoMesa(m)]);
  const listos = tarjetas.reduce((s, [, e]) => s + (e.listos ?? 0), 0);
  if (!listos) soloListos = false;
  if (!cambio('mesas', [tarjetas, mesa?.id, soloListos])) return;
  $('listos').hidden = !listos;
  $('listos').replaceChildren(icono('hecho'), plural(listos, 'plato listo', 'platos listos'));
  $('listos').setAttribute('aria-pressed', soloListos);
  $('todas').textContent = `Todas · ${tarjetas.length}`;
  $('mesas').replaceChildren(...tarjetas.filter(([, e]) => !soloListos || e.listos).map(([m, e]) => {
    const tarjeta = h('button', { className: `mesa ${e.clase}${mesa?.id === m.id ? ' elegida' : ''}`, type: 'button', onclick: () => abrirMesa(m) },
      h('span', { className: 'mesa-tit' }, h('strong', {}, nombreMesa(m)), h('span', {}, plural(m.asientos, 'lugar', 'lugares'))),
      h('span', { className: 'estado' }, e.texto),
      h('span', { className: 'mesa-pie' }, h('span', {}, e.info), e.total != null ? h('strong', {}, precio(e.total)) : ''));
    tarjeta.setAttribute('aria-pressed', mesa?.id === m.id);
    return tarjeta;
  }));
  if (!tarjetas.length) $('mesas').replaceChildren(h('p', { className: 'muted' }, 'No hay mesas cargadas.'));
}

async function refrescar() {
  let mesas;
  try {
    mesas = await api('/staff/tables'); // sin conexion llega la copia que guardo sw.js, si la hay
  } catch (e) {
    if (!(e instanceof TypeError)) throw e;
    sinRed = true; // se sigue pudiendo tomar el pedido; sale por la cola
    pintarCuenta();
    return;
  }
  // ponytail: una consulta por cuenta abierta, porque /staff/tables no trae el estado de los items.
  // Con las mesas de un cafe alcanza; si pesa, sumar los totales por estado a /staff/tables.
  const nuevas = new Map();
  let caida = false;
  await Promise.all(mesas.filter(m => m.pedido).map(async m => {
    try {
      const c = await api('/staff/orders/' + m.pedido);
      if (c.estado !== 'cerrada') nuevas.set(m.pedido, c);
    } catch (e) {
      if (!(e instanceof TypeError)) throw e;
      caida = true;
    }
  }));
  todas = mesas;
  cuentas = nuevas;
  sinRed = caida;
  if (mesa) {
    let m = mesas.find(x => x.id === mesa.id);
    if (m?.unida_a) m = mesas.find(x => x.id === m.unida_a.id); // se unio a otra: se sigue en la principal
    if (!m) return soltarMesa();
    // Una cuenta que ya se cerro (la lista de mesas puede ser una copia vieja) no cuenta como abierta.
    mesa = { ...m, pedido: nuevas.has(m.pedido) || caida ? m.pedido : null };
    cuenta = nuevas.get(mesa.pedido) ?? { items: [] };
  }
  pintarMesas();
  pintarCuenta();
  pintarUnion();
}

function pintarCuenta() {
  if (!mesa) return;
  const enCola = cola.filter(op => op.mesa_id === mesa.id).flatMap(op => op.items);
  if (!cambio('cuenta', [mesa, cuenta, carro, enCola, sinRed])) return;
  $('p-mesa').textContent = nombreMesa(mesa);
  $('p-sub').textContent = [mesa.pedido ? 'Cuenta abierta' : 'Sin cuenta abierta', plural(mesa.asientos, 'lugar', 'lugares'),
    mesa.reserva ? `Reservada ${mesa.reserva.hora} · ${mesa.reserva.nombre}` : ''].filter(Boolean).join(' · ');
  $('c-titulo').textContent = 'Agregar a ' + mesa.nombre;
  const locales = [...enCola, ...carro];
  const total = cuenta.items.filter(i => i.estado !== 'anulada').reduce((s, i) => s + i.cantidad * i.precio_centavos, 0)
    + locales.reduce((s, i) => s + i.quantity * i.precio, 0);
  $('total').textContent = precio(total);
  $('enviar').hidden = !carro.length;
  $('cerrar').disabled = !mesa.pedido || locales.length > 0 || sinRed;
  $('d-general').hidden = !carro.length || !config.dietas.length;
  const listos = cuenta.items.filter(i => i.estado === 'lista');
  $('p-listo').hidden = !listos.length;
  $('p-listo-t').textContent = plural(listos.reduce((s, i) => s + i.cantidad, 0), 'plato listo', 'platos listos');
  $('p-listo-d').textContent = listos.map(i => `${i.nombre} ×${i.cantidad}`).join(', ') + ' salió de cocina';
  const filas = [
    ...cuenta.items.map(fila),
    ...enCola.map(i => filaLocal(i, 'Esperando conexión', 'b-dg')),
    ...carro.map(i => filaLocal(i, 'Sin enviar', 'b-ne', true)),
  ];
  if (sinRed) filas.unshift(h('p', { className: 'aviso' }, 'Sin conexión: no se ve lo que ya se pidió, pero podés seguir tomando el pedido.'));
  if (!filas.length) filas.push(h('p', { className: 'muted' }, 'La cuenta está vacía.'));
  $('items').replaceChildren(...filas);
}

// Un renglon de la cuenta. Si tiene acciones (anular, entregar, quitar) se despliegan al tocarlo.
function renglon(cantidad, nombre, importe, restricciones, notas, texto, clase, botones) {
  const contenido = [
    h('span', { className: 'cant' }, cantidad + '×'),
    h('span', { className: 'nom' }, nombre, h('small', {}, [precio(importe), ...(restricciones ?? []), notas].filter(Boolean).join(' · '))),
    h('span', { className: 'badge ' + clase }, texto),
  ];
  if (!botones.length) return h('div', { className: 'it' }, h('div', { className: 'it-fila' }, ...contenido));
  return h('details', { className: 'it' }, h('summary', { className: 'it-fila' }, ...contenido), h('div', { className: 'ops' }, ...botones));
}

function fila(i) {
  const accion = (nombre, ruta, clases, pregunta) => h('button', {
    className: 'btn btn-sm ' + clases, type: 'button',
    onclick: () => {
      if (pregunta && !confirm(pregunta)) return;
      hacer(async () => { await api(ruta, 'POST'); await refrescar(); });
    },
  }, nombre);
  const botones = [];
  if (i.estado === 'lista') botones.push(accion('Entregado', `/staff/items/${i.id}/delivered`, 'btn-p'));
  if (i.estado === 'borrador' || i.estado === 'pendiente') {
    botones.push(accion('Anular', `/staff/items/${i.id}/cancel`, 'btn-dg-o', `¿Anular ${i.cantidad} × ${i.nombre}?`));
  }
  return renglon(i.cantidad, i.nombre, i.cantidad * i.precio_centavos, i.dieta, i.notas, ...ESTADOS[i.estado], botones);
}

function filaLocal(i, texto, clase, quitable = false) {
  return renglon(i.quantity, i.nombre, i.quantity * i.precio, i.diet, i.notes, texto, clase, quitable ? [h('button', {
    className: 'btn btn-sm btn-dg-o', type: 'button',
    onclick: () => { carro = carro.filter(x => x !== i); pintarCuenta(); },
  }, 'Quitar')] : []);
}

// Unir esta mesa a otra (comparten cuenta y QR), separar las que tiene unidas o pasar la cuenta a otra mesa.
function pintarUnion() {
  if (!mesa || !cambio('union', [mesa.id, mesa.pedido, todas])) return;
  const unidas = todas.filter(m => m.unida_a?.id === mesa.id);
  const destinos = todas.filter(m => m.id !== mesa.id && !m.unida_a);
  const accion = (ruta, cuerpo) => hacer(async () => { await api(ruta, 'POST', cuerpo); await refrescar(); });
  const nodos = unidas.map(u => h('button', { className: 'btn btn-sm', type: 'button', onclick: () => accion(`/staff/tables/${u.id}/unmerge`) }, 'Separar ' + u.nombre));
  if (!unidas.length && !mesa.pedido && destinos.length) {
    const sel = h('select', {}, ...destinos.map(m => h('option', { value: m.id }, `${m.nombre} (${m.asientos} lugares)`)));
    sel.setAttribute('aria-label', 'Mesa a la que se une');
    nodos.push(sel, h('button', { className: 'btn btn-sm', type: 'button', onclick: () => accion(`/staff/tables/${mesa.id}/merge`, { into: Number(sel.value) }) }, 'Unir a esa mesa'));
  }
  const libres = destinos.filter(m => !m.pedido);
  if (mesa.pedido && libres.length) {
    const sel = h('select', {}, ...libres.map(m => h('option', { value: m.id }, `${m.nombre} (${m.asientos} lugares)`)));
    sel.setAttribute('aria-label', 'Mesa a la que pasa la cuenta');
    nodos.push(h('p', { className: 'cap' }, 'Pasar la cuenta a otra mesa'), sel,
      h('button', { className: 'btn btn-sm', type: 'button', onclick: () => accion(`/staff/orders/${mesa.pedido}/move`, { into: Number(sel.value) }) }, 'Pasar la cuenta'));
  }
  const titulo = unidas.length ? 'Mesas unidas a esta' : !mesa.pedido && destinos.length ? 'Unir esta mesa a otra' : '';
  $('union').replaceChildren(...(titulo ? [h('p', { className: 'cap' }, titulo)] : []), ...nodos);
  $('mas').hidden = !nodos.length;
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
      nodos.push(h('h2', { className: 'subt' }, categoria), grilla);
    }
    grilla.append(h('button', { className: 'celda', type: 'button', onclick: () => agregar(p) },
      h('strong', {}, p.nombre), h('span', {}, precio(p.precio_centavos))));
  }
  $('menu').replaceChildren(...nodos);
}

// Barra de iconos: reemplaza a la barra lateral de la Suite solo en esta pantalla. En el telefono va abajo.
function riel(yo) {
  const enlace = (href, nombre, dibujo) => h('a', { className: 'riel-item' + (href === location.pathname ? ' activo' : ''), href }, icono(dibujo), nombre);
  const pantallas = PANTALLAS.filter(p => p.roles.includes(yo.rol) && p.href !== '/admin.html').map(p => enlace(p.href, p.nombre, p.icono));
  $('riel').replaceChildren(h('span', { className: 'logo' }, icono('taza')), ...pantallas, h('span', { className: 'hueco' }), enlace('/', 'Inicio', 'inicio'));
  // Reservas sin confirmar: el numero sobre Reservas, para que no venzan sin que nadie las vea.
  api('/staff/reservations/pending').then(p => {
    const reservas = pantallas.find(a => a.pathname === '/reservas.html');
    if (p.length && reservas) reservas.append(h('span', { className: 'badge b-wn', title: 'Reservas sin confirmar' }, String(p.length)));
  }).catch(() => {});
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
  enCarta = false;
  vistas();
  pintarCola();
  pintarCuenta();
  await sincronizar();
  await refrescar();
});

// "Entregado" del aviso: marca todos los platos listos de la cuenta.
$('entregado').onclick = () => hacer(async () => {
  try {
    for (const i of cuenta.items.filter(x => x.estado === 'lista')) await api(`/staff/items/${i.id}/delivered`, 'POST');
  } finally {
    await refrescar();
  }
});

$('agregar').onclick = () => { enCarta = true; vistas(); };
$('listos').onclick = () => { soloListos = !soloListos; pintarMesas(); };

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

// Volver y Esc: de la carta a la cuenta, de la cuenta a las mesas y de las mesas al inicio.
const yo = await iniciar(['camarero', 'admin'], () => {
  if (enCarta) { enCarta = false; vistas(); return true; }
  if (!mesa) return false;
  if (carro.length && !confirm('Hay productos sin enviar en esta mesa. ¿Salir igual?')) return true;
  soltarMesa();
  return true;
}, false);
riel(yo);
for (const id of ['c-volver', 'p-volver']) {
  $(id).append(icono('atras'));
  $(id).onclick = () => document.querySelector('.volver').click();
}
general = dietaGeneral($('general'));
dieta = casillasDieta();
$('dietas').replaceWith(dieta.nodo);
$('cantidad').max = config.max_cantidad;
$('pago').replaceChildren(...config.medios_de_pago.map(m => h('option', {}, m)));
navigator.serviceWorker?.register('/sw.js').catch(() => {}); // solo en HTTPS o localhost; sin el, igual funciona con conexion
vistas();
pintarCola();
await hacer(async () => { pintarMenu(await api('/staff/menu')); });
await hacer(refrescar);
sincronizar();
addEventListener('online', () => sincronizar().then(() => refrescar().catch(() => {})));
// Sin websockets: cada 10 s se reintenta la cola y se vuelve a pedir lo que marca cocina y lo que entra por QR.
setInterval(() => {
  if (document.querySelector('dialog[open]')) return;
  sincronizar().then(() => refrescar().catch(() => {}));
}, 10000);
