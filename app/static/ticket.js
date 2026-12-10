// Ticket de una cuenta cerrada: /ticket.html?pedido=<id>. La factura la emite JZBill; aca se muestra su numero y CAE.
import { $, h, api, iniciar, hacer, plata, config } from './comun.js';

// Con JZBill conectado la cuenta lleva factura. Si no salio al cerrar (JZBill o ARCA sin responder), se reintenta de aca.
function pintarFactura(id, factura, facturable) {
  const pendiente = !factura && config.facturacion && facturable;
  if (factura) {
    $('t-factura').textContent = `${factura.numero} · CAE ${factura.cae}`;
    $('ver-factura').href = `/api/staff/orders/${id}/invoice.pdf`;
  } else if (pendiente) {
    $('t-factura').textContent = 'Factura pendiente.';
    $('facturar').onclick = () => hacer(async () => {
      $('facturar').disabled = true;
      try {
        pintarFactura(id, (await api(`/staff/orders/${id}/invoice`, 'POST')).factura, true);
      } finally {
        $('facturar').disabled = false;
      }
    });
  }
  $('ver-factura').hidden = !factura;
  $('facturar').hidden = !pendiente;
}

await iniciar(['camarero', 'admin'], () => { location.href = '/camarero.html'; return true; });
await hacer(async () => {
  const id = Number(new URLSearchParams(location.search).get('pedido'));
  if (!Number.isInteger(id) || id < 1) throw new Error('Falta el número de pedido.');
  const p = await api('/staff/orders/' + id);
  if (p.estado !== 'cerrada') throw new Error('La cuenta todavía está abierta.');
  $('t-mesa').textContent = `${config.nombre_local} · ${p.mesa}`;
  $('t-fecha').textContent = `${new Date(p.cerrada).toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short', hourCycle: 'h23' })} · Pedido ${p.id}`;
  $('t-items').replaceChildren(...p.items.filter(i => i.estado !== 'anulada').map(i => h('div', { className: 'fila' },
    h('span', { className: 'cantidad' }, i.cantidad + '×'),
    h('span', { className: 'nombre' }, i.nombre),
    h('span', { className: 'mono' }, plata(i.cantidad * i.precio_centavos)))));
  $('t-total').textContent = plata(p.total_centavos);
  $('t-pago').textContent = 'Pago: ' + p.medio_de_pago;
  pintarFactura(id, p.factura, p.total_centavos > 0);
  $('ticket').hidden = false;
});
$('imprimir').onclick = () => print();
