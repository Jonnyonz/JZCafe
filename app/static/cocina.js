import { $, h, api, iniciar, hacer, DIETAS } from './comun.js';

const hora = iso => new Date(iso).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const NOMBRE_DIETA = Object.fromEntries(DIETAS);

// Minutos desde que entro la comanda: ambar desde los 8, rojo desde los 15.
function espera(iso) {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  return h('span', { className: 'badge ' + (min >= 15 ? 'b-dg' : min >= 8 ? 'b-wn' : 'b-ne') }, min ? `hace ${min} min` : 'recién');
}

// Marca y vuelve a pedir; si otro ya lo marco, igual se refresca para que se vea.
const marcar = ruta => hacer(async () => {
  try { await api(ruta, 'POST'); } finally { await refrescar(); }
});

// `comunes` y `notaComun` ya salen en el cartel de la comanda: en el renglon va solo lo propio del item.
function item(i, comunes, notaComun) {
  const pendiente = i.estado === 'pendiente';
  const propias = i.dieta.filter(d => !comunes.includes(d));
  const nota = i.notas === notaComun ? '' : i.notas;
  return h('div', { className: 'fila' + (pendiente ? '' : ' hecha') },
    h('span', { className: 'cantidad' }, i.cantidad + '×'),
    h('span', { className: 'nombre' }, i.producto,
      propias.length ? h('strong', { className: 'restriccion' }, propias.map(d => NOMBRE_DIETA[d] ?? d).join(' · ')) : '',
      nota ? h('span', { className: 'nota' }, nota) : ''),
    pendiente
      ? h('button', { className: 'btn btn-ok', onclick: () => marcar(`/kitchen/items/${i.id}/ready`) }, 'Lista')
      : h('span', { className: 'badge b-ok' }, 'Lista'));
}

let pintado = '';

async function refrescar() {
  const items = await api('/kitchen/items');
  // Si no cambio nada no se redibuja: redibujar justo durante un toque haria perder el clic.
  // El minuto entra en la huella para que el tiempo de espera se actualice aunque no llegue nada nuevo.
  const huella = JSON.stringify(items) + Math.floor(Date.now() / 60000);
  if (huella === pintado) return;
  pintado = huella;
  // Una tarjeta por comanda (cada envio de una mesa), de la mas vieja a la mas nueva.
  const comandas = new Map();
  for (const i of items) {
    const clave = i.pedido + '-' + i.tanda;
    if (!comandas.has(clave)) comandas.set(clave, []);
    comandas.get(clave).push(i);
  }
  $('comandas').replaceChildren(...[...comandas.values()].map(lista => {
    const pendientes = lista.filter(i => i.estado === 'pendiente');
    const alerta = lista.some(i => i.dieta.length);
    // Con un solo item no hay nada que juntar: la restriccion ya se lee en su renglon.
    const comunes = lista.length > 1 ? lista[0].dieta.filter(d => lista.every(i => i.dieta.includes(d))) : [];
    const notaComun = comunes.length && lista.every(i => i.notas === lista[0].notas) ? lista[0].notas : null;
    return h('article', { className: 'tarjeta comanda' + (alerta ? ' alerta' : '') },
      h('h2', {},
        h('span', {}, lista[0].mesa, h('span', { className: 'cap' }, `pedido ${lista[0].tanda} · ${hora(lista[0].enviado)}`)),
        espera(lista[0].enviado)),
      comunes.length ? h('p', { className: 'cartel' },
        h('strong', {}, 'Toda la comanda: ' + comunes.map(d => NOMBRE_DIETA[d] ?? d).join(' · ')),
        notaComun ? h('span', {}, notaComun) : '') : '',
      ...lista.map(i => item(i, comunes, notaComun)),
      pendientes.length > 1
        ? h('button', { className: 'btn btn-ok toda', onclick: () => marcar(`/kitchen/items/${pendientes[0].id}/ready-all`) }, 'Comanda lista')
        : '');
  }));
  if (!items.length) $('comandas').replaceChildren(h('p', { className: 'muted' }, 'No hay comandas pendientes.'));
}

await iniciar(['cocina', 'admin']);
await hacer(refrescar);
// Sin websockets: se vuelve a pedir cada 5 s.
setInterval(() => refrescar().catch(() => {}), 5000);
