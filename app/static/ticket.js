// Ticket de una cuenta cerrada: /ticket.html?pedido=<id>. No es factura (esa parte va con JZBill).
import { $, h, api, iniciar, hacer, plata } from './comun.js';

const PAGOS = { efectivo: 'Efectivo', tarjeta: 'Tarjeta', mercadopago: 'Mercado Pago', transferencia: 'Transferencia' };

await iniciar(['camarero', 'admin'], () => { location.href = '/camarero.html'; return true; });
await hacer(async () => {
  const id = Number(new URLSearchParams(location.search).get('pedido'));
  if (!Number.isInteger(id) || id < 1) throw new Error('Falta el número de pedido.');
  const p = await api('/staff/orders/' + id);
  if (p.estado !== 'cerrada') throw new Error('La cuenta todavía está abierta.');
  $('t-mesa').textContent = p.mesa;
  $('t-fecha').textContent = `${new Date(p.cerrada).toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short', hourCycle: 'h23' })} · Pedido ${p.id}`;
  $('t-items').replaceChildren(...p.items.filter(i => i.estado !== 'anulada').map(i => h('div', { className: 'fila' },
    h('span', { className: 'cantidad' }, i.cantidad + '×'),
    h('span', { className: 'nombre' }, i.nombre),
    h('span', { className: 'mono' }, plata(i.cantidad * i.precio_centavos)))));
  $('t-total').textContent = plata(p.total_centavos);
  $('t-pago').textContent = 'Pago: ' + PAGOS[p.medio_de_pago];
  $('ticket').hidden = false;
});
$('imprimir').onclick = () => print();
