import { $, h, api, iniciar, hacer } from './comun.js';

const hora = iso => iso ? new Date(iso).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }) : '';

// Minutos desde que entro lo mas viejo de la mesa: ambar desde los 8, rojo desde los 15.
function espera(iso) {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  return h('span', { className: 'badge ' + (min >= 15 ? 'b-dg' : min >= 8 ? 'b-wn' : 'b-ne') }, min ? `hace ${min} min` : 'recién');
}

let pintado = '';

async function refrescar() {
  const items = await api('/kitchen/items');
  // Si no cambio nada no se redibuja: redibujar justo durante un toque haria perder el clic.
  // El minuto entra en la huella para que el tiempo de espera se actualice aunque no llegue nada nuevo.
  const huella = JSON.stringify(items) + Math.floor(Date.now() / 60000);
  if (huella === pintado) return;
  pintado = huella;
  // Una tarjeta por mesa, en el orden en que llego su primer item.
  const mesas = new Map();
  for (const i of items) {
    if (!mesas.has(i.mesa)) mesas.set(i.mesa, []);
    mesas.get(i.mesa).push(i);
  }
  $('comandas').replaceChildren(...[...mesas].map(([mesa, lista]) =>
    h('article', { className: 'tarjeta comanda' },
      h('h2', {}, mesa, espera(lista[0].enviado)),
      ...lista.map(i => h('div', { className: 'fila' },
        h('span', { className: 'cantidad' }, i.cantidad + '×'),
        h('span', { className: 'nombre' }, i.producto, i.notas ? h('span', { className: 'nota' }, i.notas) : ''),
        h('span', { className: 'muted mono' }, hora(i.enviado)),
        h('button', {
          className: 'btn btn-ok',
          onclick: () => hacer(async () => {
            // Si otro ya lo marco, igual se refresca para que desaparezca.
            try { await api(`/kitchen/items/${i.id}/ready`, 'POST'); } finally { await refrescar(); }
          }),
        }, 'Lista'))))));
  if (!items.length) $('comandas').replaceChildren(h('p', { className: 'muted' }, 'No hay comandas pendientes.'));
}

await iniciar(['cocina', 'admin']);
await hacer(refrescar);
// Sin websockets: se vuelve a pedir cada 5 s.
setInterval(() => refrescar().catch(() => {}), 5000);
