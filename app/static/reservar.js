// Pagina publica de reservas. /reservar.html: pedir una reserva. /r/<token>: ver la propia y cancelarla.
// La reserva entra pendiente y sin mesa: el local la confirma y le asigna mesa.
import { $, h, api, hacer } from './comun.js';

const ESTADOS = {
  pendiente: ['Pendiente de confirmación', 'b-wn'], confirmada: ['Confirmada', 'b-ok'], cancelada: ['Cancelada', 'b-ne'],
  cumplida: ['Cumplida', 'b-ne'], no_show: ['No se presentó', 'b-ne'], vencida: ['Venció sin confirmarse', 'b-ne'],
};
const fechaLarga = iso => new Date(iso + 'T12:00').toLocaleDateString('es-AR', { weekday: 'long', day: 'numeric', month: 'long' });
const detalle = r => `${fechaLarga(r.dia)} a las ${r.hora}, para ${r.personas} ${r.personas === 1 ? 'persona' : 'personas'}.`;
const local = nombre => { $('local').textContent = nombre; document.title = 'Reservar · ' + nombre; };

const token = location.pathname.startsWith('/r/') ? location.pathname.slice(3) : null;

function pintarMia(r) {
  local(r.local);
  $('titulo').textContent = 'Tu reserva';
  $('mia-nombre').textContent = r.nombre;
  $('mia-detalle').textContent = detalle(r);
  const [texto, clase] = ESTADOS[r.estado];
  $('mia-estado').textContent = texto;
  $('mia-estado').className = 'badge ' + clase;
  $('cancelar').hidden = !['pendiente', 'confirmada'].includes(r.estado);
  $('mia').hidden = false;
}

async function turnos() {
  const f = $('f-reservar');
  const personas = Number(f.party_size.value);
  const horas = f.day.value && personas >= 1 ? await api(`/public/reservations/slots?day=${f.day.value}&personas=${personas}`) : [];
  const elegida = f.at.value;
  f.at.replaceChildren(...horas.map(x => h('option', { selected: x === elegida }, x)));
  $('sin-turnos').hidden = horas.length > 0;
  $('reservar').disabled = !horas.length;
}

if (token) {
  $('cancelar').onclick = () => {
    if (confirm('¿Cancelar la reserva?')) hacer(async () => pintarMia(await api(`/public/reservations/by-token/${token}/cancel`, 'POST')));
  };
  await hacer(async () => pintarMia(await api('/public/reservations/by-token/' + token)));
} else {
  await hacer(async () => {
    const info = await api('/public/reservations/info');
    local(info.local);
    if (!info.habilitada) { $('cerrada').hidden = false; return; }
    const f = $('f-reservar');
    f.day.min = f.day.value = info.desde;
    f.day.max = info.hasta;
    f.party_size.max = info.max_personas;
    f.day.onchange = f.party_size.onchange = () => hacer(turnos);
    f.onsubmit = e => {
      e.preventDefault();
      hacer(async () => {
        const r = await api('/public/reservations', 'POST', {
          customer_name: f.customer_name.value, phone: f.phone.value, party_size: Number(f.party_size.value),
          day: f.day.value, at: f.at.value, notes: f.notes.value,
        });
        $('hecha-detalle').textContent = detalle(r);
        $('hecha-enlace').href = r.cancelar;
        $('hecha-enlace').textContent = location.origin + r.cancelar;
        f.hidden = true;
        $('hecha').hidden = false;
      }).then(() => { if (!f.hidden) return turnos().catch(() => {}); }); // si lo rechazaron por cupo, se actualizan los horarios
    };
    await turnos();
    f.hidden = false;
  });
}
