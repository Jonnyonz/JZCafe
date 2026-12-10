import { $, h, api, iniciar, hacer } from './comun.js';

const ESTADOS = {
  pendiente: ['Sin confirmar', 'b-wn'],
  confirmada: ['Confirmada', 'b-in'],
  cumplida: ['Llegó', 'b-ok'],
  no_show: ['No vino', 'b-dg'],
  cancelada: ['Cancelada', 'b-ne'],
  vencida: ['Vencida', 'b-ne'],
};
const VIGENTES = ['pendiente', 'confirmada'];
const f = $('f-reserva');

let dia = null;      // 'AAAA-MM-DD' que se esta viendo; null = hoy segun el servidor (hora del local)
let hoy = null;
let mesas = [];
let editando = null; // reserva que se esta editando en el formulario; null = alta

const opcionesMesa = elegida => [h('option', { value: '' }, 'Sin asignar'),
  ...mesas.filter(m => !m.unida_a || m.id === elegida).map(m => h('option', { value: m.id, selected: m.id === elegida },
    `${m.nombre} · ${m.asientos} asientos${m.unidas.length ? ' (con ' + m.unidas.join(', ') + ')' : ''}`))];

const cambiar = (id, cuerpo) => hacer(async () => {
  // Se repinta siempre: si el cambio fue rechazado, el selector de mesa tiene que volver a lo que quedo guardado.
  try { await api('/staff/reservations/' + id, 'PATCH', cuerpo); } finally { pintado = ''; await refrescar(); }
});

function fila(r) {
  const vigente = VIGENTES.includes(r.estado);
  const [texto, clase] = ESTADOS[r.estado];
  const mesa = h('select', { className: 'mesa-sel', disabled: !vigente }, ...opcionesMesa(r.mesa_id));
  mesa.setAttribute('aria-label', 'Mesa de ' + r.nombre);
  mesa.onchange = () => cambiar(r.id, { table_id: mesa.value ? Number(mesa.value) : null });
  const boton = (nombre, cuerpo, clases = '', pregunta) => h('button', {
    className: 'btn btn-sm ' + clases,
    onclick: () => { if (!pregunta || confirm(pregunta)) cambiar(r.id, cuerpo); },
  }, nombre);
  return h('div', { className: 'fila reserva' + (vigente ? '' : ' pasada') },
    h('span', { className: 'hora' }, r.hora),
    h('span', { className: 'nombre' },
      h('strong', {}, `${r.nombre} · ${r.personas} ${r.personas === 1 ? 'persona' : 'personas'}`),
      h('a', { href: 'tel:' + r.telefono, className: 'mono' }, r.telefono),
      r.notas ? h('span', { className: 'nota' }, r.notas) : ''),
    mesa,
    h('span', { className: 'badge ' + clase }, texto),
    ...(vigente ? [
      r.estado === 'pendiente' ? boton('Confirmar', { status: 'confirmada' }, 'btn-p') : '',
      boton('Llegó', { status: 'cumplida' }, 'btn-ok'),
      boton('No vino', { status: 'no_show' }),
      h('button', { className: 'btn btn-sm', onclick: () => editar(r) }, 'Editar'),
      boton('Cancelar', { status: 'cancelada' }, 'btn-dg-o', `¿Cancelar la reserva de ${r.nombre}?`),
    ] : [boton('Reabrir', { status: 'confirmada' })]));
}

let pintado = '';
async function refrescar() {
  const [r, pendientes] = await Promise.all([api('/staff/reservations' + (dia ? '?day=' + dia : '')), api('/staff/reservations/pending')]);
  hoy ??= r.dia;
  dia = r.dia;
  $('dia').value = dia;
  if (!f.day.value) f.day.value = dia;
  // Si no cambio nada no se redibuja: redibujar justo durante un toque haria perder el clic.
  const huella = JSON.stringify([r, pendientes]);
  if (huella === pintado) return;
  pintado = huella;
  // Sin confirmar de otros dias: un toque lleva a ese dia.
  const otras = pendientes.filter(x => x.dia !== r.dia);
  $('pendientes').hidden = !otras.length;
  $('pendientes').replaceChildren(h('strong', {}, otras.length === 1 ? 'Hay 1 reserva sin confirmar en otro día' : `Hay ${otras.length} reservas sin confirmar en otros días`),
    h('div', { className: 'acciones' }, ...otras.map(x => h('button', { className: 'btn btn-sm', type: 'button', onclick: () => { dia = x.dia; hacer(refrescar); } },
      `${x.dia.split('-').reverse().slice(0, 2).join('/')} ${x.hora} · ${x.nombre} (${x.personas})`))));
  const vigentes = r.reservas.filter(x => VIGENTES.includes(x.estado));
  $('resumen').textContent = vigentes.length
    ? `${vigentes.length} por llegar · ${vigentes.reduce((s, x) => s + x.personas, 0)} personas` : '';
  $('reservas').replaceChildren(...r.reservas.map(fila));
  if (!r.reservas.length) $('reservas').replaceChildren(h('p', { className: 'muted' }, 'No hay reservas para este día.'));
}

function irA(nuevo) {
  dia = nuevo;
  if (!editando) f.day.value = nuevo;
  return hacer(refrescar);
}
// Al mediodia para que sumar dias no cruce de fecha por la zona horaria.
const mover = delta => {
  const d = new Date(dia + 'T12:00:00');
  d.setDate(d.getDate() + delta);
  irA(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`);
};
$('antes').onclick = () => mover(-1);
$('despues').onclick = () => mover(1);
$('hoy').onclick = () => irA(hoy);
$('dia').onchange = () => { if ($('dia').value) irA($('dia').value); };

function editar(r) {
  editando = r;
  f.customer_name.value = r.nombre;
  f.phone.value = r.telefono;
  f.party_size.value = r.personas;
  f.day.value = dia;
  f.at.value = r.hora;
  f.table_id.replaceChildren(...opcionesMesa(r.mesa_id));
  f.notes.value = r.notas;
  $('f-titulo').textContent = 'Editar reserva';
  $('guardar').textContent = 'Guardar cambios';
  $('dejar').hidden = false;
  f.customer_name.focus();
}

function limpiar() {
  editando = null;
  f.reset();
  f.day.value = dia;
  f.table_id.replaceChildren(...opcionesMesa(null));
  $('f-titulo').textContent = 'Nueva reserva';
  $('guardar').textContent = 'Guardar reserva';
  $('dejar').hidden = true;
}
$('dejar').onclick = limpiar;

f.onsubmit = e => {
  e.preventDefault();
  hacer(async () => {
    const cuerpo = {
      customer_name: f.customer_name.value, phone: f.phone.value, party_size: Number(f.party_size.value),
      day: f.day.value, at: f.at.value, table_id: f.table_id.value ? Number(f.table_id.value) : null, notes: f.notes.value,
    };
    if (editando) await api('/staff/reservations/' + editando.id, 'PATCH', cuerpo);
    else await api('/staff/reservations', 'POST', cuerpo);
    $('error').textContent = '';
    dia = cuerpo.day; // se muestra el dia de la reserva que se acaba de guardar
    limpiar();
    await refrescar();
  });
};

await iniciar(['camarero', 'admin'], () => {
  if (!editando) return false;
  limpiar();
  return true;
});
await hacer(async () => {
  mesas = await api('/staff/tables');
  f.table_id.replaceChildren(...opcionesMesa(null));
  await refrescar();
});
// Sin websockets: se vuelve a pedir cada 30 s (otro puede estar cargando reservas). Mientras se edita no hace falta frenar: el formulario no se redibuja.
setInterval(() => refrescar().catch(() => {}), 30000);
