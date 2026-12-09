import { $, h, api, sesion, PANTALLAS } from './comun.js';

const permitidas = rol => PANTALLAS.filter(p => p.roles.includes(rol));

const yo = await sesion();
if (yo) {
  $('quien').textContent = yo.usuario;
  $('pantallas').replaceChildren(
    ...permitidas(yo.rol).map(p => h('a', { className: 'celda', href: p.href }, h('strong', {}, p.nombre))),
  );
  $('salir').onclick = async () => {
    await api('/auth/logout', 'POST').catch(() => {});
    location.reload();
  };
  $('inicio').hidden = false;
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
    // Recien ingresado: directo a su pantalla si tiene una sola.
    const mias = permitidas(r.rol);
    location.href = mias.length === 1 ? mias[0].href : '/';
  } catch (err) {
    $('error').textContent = err.message;
  }
};
