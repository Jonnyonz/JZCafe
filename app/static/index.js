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
} else {
  $('acceso').hidden = false;
  $('usuario').focus();
}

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
