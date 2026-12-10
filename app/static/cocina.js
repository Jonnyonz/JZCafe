import { $, h, api, iniciar, hacer, config, icono } from './comun.js';

const hora = cuando => new Date(cuando).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const minutos = iso => Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));

// Marca y vuelve a pedir; si otro ya lo marco, igual se refresca para que se vea.
const marcar = ruta => hacer(async () => {
  try { await api(ruta, 'POST'); } finally { await refrescar(); }
});

// `comunes` y `notaComun` ya salen en el cartel de la comanda: en el renglon va solo lo propio del item.
// Un plato pendiente es un boton: tocarlo lo marca listo solo a el.
function item(i, comunes, notaComun) {
  const propias = i.dieta.filter(d => !comunes.includes(d));
  const nota = i.notas === notaComun ? '' : i.notas;
  const hijos = [
    h('span', { className: 'k-cant' }, String(i.cantidad)),
    h('span', { className: 'k-nom' }, i.producto,
      nota ? h('span', { className: 'nota' }, nota) : '',
      propias.length ? h('strong', { className: 'k-rest' }, propias.join(' · ')) : ''),
  ];
  if (i.estado !== 'pendiente') return h('div', { className: 'k-item hecha' }, ...hijos, h('span', { className: 'badge b-ok' }, 'Listo'));
  return h('button', { className: 'k-item', type: 'button', title: 'Marcar listo solo este plato', onclick: () => marcar(`/kitchen/items/${i.id}/ready`) }, ...hijos);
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
  $('cuenta').textContent = `Todas · ${comandas.size}`;
  $('comandas').replaceChildren(...[...comandas.values()].map(lista => {
    const pendientes = lista.filter(i => i.estado === 'pendiente');
    // Con un solo item no hay nada que juntar: la restriccion ya se lee en su renglon.
    const comunes = lista.length > 1 ? lista[0].dieta.filter(d => lista.every(i => i.dieta.includes(d))) : [];
    const notaComun = comunes.length && lista.every(i => i.notas === lista[0].notas) ? lista[0].notas : null;
    // El color de la cabecera sale de los minutos de espera y de los avisos de Configuracion.
    const min = minutos(lista[0].enviado);
    const color = min >= config.cocina_demora_min ? ' k-demora' : min >= config.cocina_aviso_min ? ' k-aviso' : '';
    return h('article', { className: 'comanda' + color },
      h('header', { className: 'k-tit' },
        h('strong', {}, lista[0].mesa),
        h('span', { className: 'k-min' }, icono('reloj'), min ? `${min} min` : 'recién')),
      h('p', { className: 'k-origen' }, `Pedido ${lista[0].tanda} · ${hora(lista[0].enviado)}`),
      comunes.length ? h('p', { className: 'k-cartel' }, 'Toda la comanda: ' + comunes.join(' · '),
        notaComun ? h('span', {}, notaComun) : '') : '',
      ...lista.map(i => item(i, comunes, notaComun)),
      pendientes.length ? h('button', {
        className: 'k-listo', type: 'button',
        onclick: () => marcar(`/kitchen/items/${pendientes[0].id}/${pendientes.length > 1 ? 'ready-all' : 'ready'}`),
      }, 'Listo') : '');
  }));
  if (!items.length) $('comandas').replaceChildren(h('p', { className: 'muted' }, 'No hay comandas pendientes.'));
}

await iniciar(['cocina', 'admin'], undefined, false);
$('leyenda').textContent = `Colores por tiempo de espera: verde hasta ${config.cocina_aviso_min} min · ámbar hasta ${config.cocina_demora_min} · rojo después (se cambian en Configuración)`;
const reloj = () => { $('reloj').textContent = hora(Date.now()); };
reloj();
setInterval(reloj, 10000);
await hacer(refrescar);
// Sin websockets: se vuelve a pedir cada 5 s. El punto de "En vivo" se apaga si el ultimo pedido fallo.
setInterval(() => refrescar().then(
  () => $('vivo').classList.remove('caido'),
  () => $('vivo').classList.add('caido')), 5000);
