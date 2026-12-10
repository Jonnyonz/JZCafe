import { $, h, api, sesion, marco, icono, config, PANTALLAS } from './comun.js';

const permitidas = rol => PANTALLAS.filter(p => p.roles.includes(rol));

// Numeros del momento, segun lo que el rol puede ver. Si alguno falla, simplemente no se muestra.
async function indicadores(rol) {
  const kpi = (titulo, valor, detalle) => h('div', { className: 'kpi' },
    h('span', { className: 'cap' }, titulo), h('strong', {}, String(valor)), h('span', { className: 'muted' }, detalle));
  const pedir = ruta => api(ruta).catch(() => null);
  let [mesas, cocina, vencen] = await Promise.all([
    rol === 'cocina' ? null : pedir('/staff/tables'),
    rol === 'camarero' ? null : pedir('/kitchen/items'),
    rol === 'admin' ? pedir('/admin/reports/expiring') : null,
  ]);
  const reservas = rol === 'cocina' ? null : await pedir('/staff/reservations');
  const sinConfirmar = rol === 'cocina' ? null : await pedir('/staff/reservations/pending');
  const tarjetas = [];
  if (mesas) {
    const abiertas = mesas.filter(m => m.pedido).length;
    tarjetas.push(kpi('Mesas con cuenta abierta', abiertas, `de ${mesas.length} mesas`));
  }
  if (cocina) {
    cocina = cocina.filter(i => i.estado === 'pendiente');
    const espera = cocina.length ? Math.round((Date.now() - new Date(cocina[0].enviado)) / 60000) : 0;
    tarjetas.push(kpi('En cocina', cocina.length, cocina.length ? `el más viejo espera hace ${espera} min` : 'nada pendiente'));
  }
  if (reservas) {
    const vigentes = reservas.reservas.filter(r => r.estado === 'pendiente' || r.estado === 'confirmada');
    tarjetas.push(kpi('Reservas de hoy', vigentes.length,
      vigentes.length ? `la próxima a las ${vigentes[0].hora}` : 'ninguna por llegar'));
  }
  if (sinConfirmar?.length) tarjetas.push(kpi('Reservas sin confirmar', sinConfirmar.length, 'confirmalas en Reservas antes de que venzan'));
  if (vencen) tarjetas.push(kpi('Lotes por vencer', vencen.length, `en los próximos ${config.vencimiento_aviso_dias} días`));
  $('kpis').replaceChildren(...tarjetas);
  $('kpis').hidden = !tarjetas.length;
}

const yo = await sesion();
if (yo) {
  $('inicio').hidden = false;
  marco(yo);
  $('saludo').textContent = 'Hola, ' + yo.usuario;
  $('pantallas').replaceChildren(...permitidas(yo.rol).map(p => h('a', { className: 'celda', href: p.href },
    icono(p.icono), h('strong', {}, p.nombre), h('span', { className: 'muted' }, p.detalle))));
  indicadores(yo.rol);
} else if ((await api('/setup').catch(() => ({}))).pendiente) {
  // Instalacion nueva: sin usuarios no hay con quien ingresar.
  $('configuracion').hidden = false;
  $('c-token').focus();
} else {
  $('acceso').hidden = false;
  $('usuario').focus();
}

$('configuracion').onsubmit = async e => {
  e.preventDefault();
  if ($('c-clave').value !== $('c-clave2').value) {
    $('c-error').textContent = 'Las claves no coinciden.';
    return;
  }
  try {
    await api('/setup', 'POST', {
      setup_token: $('c-token').value.trim(), username: $('c-usuario').value.trim(), password: $('c-clave').value,
    });
    $('usuario').value = $('c-usuario').value.trim();
    $('configuracion').hidden = true;
    $('creado').hidden = false;
    $('acceso').hidden = false;
    $('clave').focus();
  } catch (err) {
    $('c-error').textContent = err.message;
  }
};

$('acceso').onsubmit = async e => {
  e.preventDefault();
  try {
    const r = await api('/auth/login', 'POST', { username: $('usuario').value.trim(), password: $('clave').value });
    // Recien ingresado: camarero y cocina van directo a su pantalla de trabajo.
    const mias = permitidas(r.rol);
    location.href = r.rol === 'admin' ? '/' : mias[0].href;
  } catch (err) {
    $('error').textContent = err.message;
  }
};
