import { $, h, api, iniciar, hacer, plata, config, usarConfig, SECCIONES } from './comun.js';

const adm = (ruta, cuerpo, metodo = 'POST') => api('/admin' + ruta, metodo, cuerpo);
const leer = ruta => api('/admin' + ruta);
const fecha = iso => iso.split('-').reverse().join('/');
const vacio = texto => h('p', { className: 'muted' }, texto);
const lista = (id, filas, textoVacio) => $(id).replaceChildren(...(filas.length ? filas : [vacio(textoVacio)]));

let tab = 'menu';

// Boton de fila: corre la accion y recarga la pestaña. Si la accion devuelve false, no recarga.
const boton = (texto, fn, clases = '') => h('button', {
  className: 'btn btn-sm ' + clases,
  type: 'button',
  onclick: () => hacer(async () => { if (await fn() !== false) await cargar(); }),
}, texto);

// Formulario fijo de la pagina: manda sus campos, se limpia y recarga.
function alEnviar(id, fn) {
  $(id).onsubmit = e => {
    e.preventDefault();
    const f = e.target;
    hacer(async () => {
      await fn(Object.fromEntries(new FormData(f)));
      f.reset();
      await cargar();
    });
  };
}

// Dialogo generico: devuelve los valores en el orden de `campos`. Si se cancela, la promesa no se resuelve.
// Se escucha el envio del formulario y no el evento close, que no todos los navegadores embebidos disparan.
function pedir(titulo, campos) {
  $('dlg-titulo').textContent = titulo;
  const entradas = campos.map(c => {
    const e = c.opciones
      ? h('select', {}, ...c.opciones.map(([valor, texto]) => h('option', { value: valor }, texto)))
      : h('input', { type: c.tipo ?? 'text' });
    for (const [k, v] of Object.entries(c.attrs ?? {})) e.setAttribute(k, v);
    if (c.tipo === 'checkbox') e.checked = !!c.valor;
    else e.value = c.valor ?? '';
    return e;
  });
  $('dlg-campos').replaceChildren(...(campos.length
    ? campos.map((c, i) => h('label', {}, c.etiqueta, entradas[i]))
    : [vacio('No hay nada para cargar todavía.')]));
  $('dlg').showModal();
  return new Promise(resolver => {
    $('f-dlg').onsubmit = e => {
      if (e.submitter?.value === 'ok') resolver(entradas.map((x, i) => campos[i].tipo === 'checkbox' ? x.checked : x.value));
    };
  });
}

// --- Menu ---

async function verMenu() {
  const [categorias, productos, insumos] = await Promise.all([leer('/categories'), leer('/products'), leer('/ingredients')]);
  $('p-categoria').replaceChildren(...categorias.map(c => h('option', { value: c.id }, c.name)));
  lista('productos', productos.map(p => h('div', { className: 'fila' },
    p.photo ? h('img', { className: 'mini', src: '/fotos/' + p.photo, alt: '' }) : h('span', { className: 'mini' }),
    h('span', { className: 'nombre' },
      h('strong', {}, p.name),
      h('span', { className: 'muted desc' }, p.categoria + (p.description ? ' · ' + p.description : ''))),
    h('span', { className: 'mono' }, plata(p.price_cents)),
    h('span', { className: 'badge ' + (p.active ? 'b-ok' : 'b-ne') }, p.active ? 'Visible' : 'Oculto'),
    boton('Editar', () => editar(p, categorias)),
    boton('Receta', () => receta(p, insumos)),
    subirFoto(p))), 'Todavía no hay productos. Cargá primero una categoría.');
}

async function editar(p, categorias) {
  const v = await pedir('Editar ' + p.name, [
    { etiqueta: 'Nombre', valor: p.name, attrs: { required: '', maxlength: 120 } },
    { etiqueta: 'Descripción', valor: p.description, attrs: { maxlength: 500 } },
    { etiqueta: 'Precio ($)', tipo: 'number', valor: p.price_cents / 100, attrs: { required: '', min: 0, step: '0.01' } },
    { etiqueta: 'Categoría', opciones: categorias.map(c => [c.id, c.name]), valor: p.category_id },
    { etiqueta: 'Visible en el menú', tipo: 'checkbox', valor: p.active },
  ]);
  await adm('/products/' + p.id, {
    name: v[0], description: v[1], price_cents: Math.round(v[2] * 100), category_id: Number(v[3]), active: v[4],
  }, 'PATCH');
}

async function receta(p, insumos) {
  const actual = new Map((await leer(`/products/${p.id}/recipe`)).map(r => [r.ingredient_id, r.quantity]));
  const v = await pedir(`Receta de ${p.name}: cantidad por unidad vendida`, insumos.map(i => (
    { etiqueta: `${i.name} (${i.unit})`, tipo: 'number', valor: actual.get(i.id) ?? '', attrs: { min: 0, step: '0.001', placeholder: 'No lleva' } })));
  const items = insumos.map((i, k) => ({ ingredient_id: i.id, quantity: Number(v[k]) })).filter(l => l.quantity > 0);
  await adm(`/products/${p.id}/recipe`, { items }, 'PUT');
}

function subirFoto(p) {
  const archivo = h('input', {
    type: 'file',
    accept: 'image/jpeg,image/png,image/webp',
    hidden: true,
    onchange: () => hacer(async () => {
      if (!archivo.files[0]) return;
      await adm(`/products/${p.id}/photo`, archivo.files[0], 'PUT');
      await cargar();
    }),
  });
  return h('label', { className: 'btn btn-sm' }, 'Foto', archivo);
}

// --- Stock ---

async function verStock() {
  const insumos = await leer('/ingredients');
  lista('insumos', insumos.map(i => h('div', { className: 'tarjeta comanda' },
    h('div', { className: 'fila' },
      h('strong', { className: 'nombre' }, i.name),
      h('span', { className: 'mono' }, `${i.stock} ${i.unit}`),
      boton('Ingresar lote', async () => {
        const v = await pedir('Ingreso de ' + i.name, [
          { etiqueta: `Cantidad (${i.unit})`, tipo: 'number', attrs: { required: '', min: '0.001', step: '0.001' } },
          { etiqueta: 'Vencimiento (opcional)', tipo: 'date' },
        ]);
        await adm(`/ingredients/${i.id}/lots`, { quantity: v[0], expires_on: v[1] || null });
      })),
    ...i.lots.map(l => h('div', { className: 'fila' },
      h('span', { className: 'nombre muted' }, l.expires_on ? 'Vence el ' + fecha(l.expires_on) : 'Sin vencimiento'),
      h('span', { className: 'mono' }, `${l.quantity} ${i.unit}`),
      boton('Merma', async () => {
        const v = await pedir(`Merma de ${i.name}`, [
          { etiqueta: `Cantidad que se tiró (${i.unit})`, tipo: 'number', attrs: { required: '', min: '0.001', max: l.quantity, step: '0.001' } },
        ]);
        await adm(`/lots/${l.id}/waste`, { quantity: v[0] });
      }, 'btn-dg-o'))))), 'Todavía no hay insumos.');
}

// --- Mesas ---

async function mostrarQr(nombre, token) {
  const url = `${location.origin}/m/${token}`;
  const { svg } = await adm('/qr', { text: url });
  $('qr-nombre').textContent = nombre;
  $('qr-url').textContent = url;
  $('qr-dibujo').replaceChildren(new DOMParser().parseFromString(svg, 'image/svg+xml').documentElement);
  $('qr').hidden = false;
  scrollTo(0, 0);
}

async function verMesas() {
  const mesas = await leer('/tables');
  lista('mesas', mesas.map(m => h('div', { className: 'fila' },
    h('label', { className: 'nombre-mesa' },
      h('input', { value: m.name, required: true, maxLength: 40, ariaLabel: 'Nombre de la mesa', onchange: e => hacer(async () => {
        if (e.target.reportValidity()) try { await adm('/tables/' + m.id, { name: e.target.value.trim() }, 'PATCH'); } finally { await cargar(); }
      }) })),
    h('label', { className: 'corto' }, 'Asientos',
      h('input', { type: 'number', min: 1, max: 99, value: m.seats, onchange: e => hacer(async () => {
        if (e.target.reportValidity()) await adm('/tables/' + m.id, { seats: Number(e.target.value) }, 'PATCH');
      }) })),
    m.active ? '' : h('span', { className: 'badge b-ne' }, 'Desactivada'),
    boton('Nuevo QR', async () => {
      if (!confirm(`El QR actual de ${m.name} va a dejar de funcionar. ¿Generar uno nuevo?`)) return false;
      await mostrarQr(m.name, (await adm(`/tables/${m.id}/rotate-token`)).token_qr);
    }),
    boton(m.active ? 'Desactivar' : 'Activar', () => adm('/tables/' + m.id, { active: !m.active }, 'PATCH')))),
  'Todavía no hay mesas.');
}

// --- Usuarios ---

const ROLES = { admin: 'Administrador', camarero: 'Camarero', cocina: 'Cocina' };

async function verUsuarios() {
  const usuarios = await leer('/users');
  lista('usuarios', usuarios.map(u => h('div', { className: 'fila' },
    h('strong', { className: 'nombre' }, u.username),
    h('span', { className: 'muted' }, ROLES[u.role]),
    h('span', { className: 'badge ' + (u.active ? 'b-ok' : 'b-ne') }, u.active ? 'Activo' : 'Desactivado'),
    boton('Cambiar clave', async () => {
      const v = await pedir('Clave nueva de ' + u.username, [
        { etiqueta: 'Clave (mínimo 12 caracteres)', tipo: 'password', attrs: { required: '', minlength: 12, maxlength: 200, autocomplete: 'new-password' } },
      ]);
      await adm('/users/' + u.id, { password: v[0] }, 'PATCH');
    }),
    boton(u.active ? 'Desactivar' : 'Activar', () => adm('/users/' + u.id, { active: !u.active }, 'PATCH')))), '');
}

// --- Reportes ---

// Fecha local 'AAAA-MM-DD' de hace n dias.
const haceDias = n => { const d = new Date(); d.setDate(d.getDate() - n); return d.toLocaleDateString('sv'); };
const fVentas = $('f-ventas');
const rango = dias => { fVentas.desde.value = haceDias(dias - 1); fVentas.hasta.value = haceDias(0); };
rango(30);
fVentas.onsubmit = e => { e.preventDefault(); hacer(verReportes); };
for (const b of fVentas.querySelectorAll('[data-dias]')) b.onclick = () => { rango(Number(b.dataset.dias)); hacer(verReportes); };

async function verReportes() {
  const [v, vencen] = await Promise.all([
    leer(`/reports/sales?desde=${fVentas.desde.value}&hasta=${fVentas.hasta.value}`), leer('/reports/expiring')]);
  const dato = (titulo, valor) => h('div', { className: 'kpi' }, h('span', { className: 'cap' }, titulo), h('strong', {}, valor));
  $('r-total').replaceChildren(dato('Total vendido', plata(v.total_centavos)), dato('Cuentas cerradas', String(v.cuentas)),
    dato('Promedio por cuenta', plata(v.cuentas ? v.total_centavos / v.cuentas : 0)));
  const fila = (nombre, medio, importe) => h('div', { className: 'fila' },
    h('span', { className: 'nombre' }, nombre), h('span', { className: 'muted' }, medio), h('span', { className: 'mono' }, plata(importe)));
  const cuentas = n => n === 1 ? '1 cuenta' : n + ' cuentas';
  lista('r-dias', v.por_dia.map(d => fila(fecha(d.dia), cuentas(d.cuentas), d.total_centavos)), 'Sin ventas en esas fechas.');
  lista('r-medios', v.por_medio_de_pago.map(m => fila(m.medio_de_pago, cuentas(m.cuentas), m.total_centavos)), 'Sin ventas en esas fechas.');
  lista('r-vendidos', v.por_producto.slice(0, 20).map(p => h('div', { className: 'fila' },
    h('span', { className: 'cantidad' }, p.unidades + '×'),
    h('span', { className: 'nombre' }, p.nombre),
    h('span', { className: 'mono' }, plata(p.total_centavos)))), 'Sin ventas en esas fechas.');
  lista('r-vencen', vencen.map(l => h('div', { className: 'fila' },
    h('span', { className: 'nombre' }, l.insumo),
    h('span', { className: 'mono' }, String(l.cantidad)),
    h('span', { className: 'muted' }, 'Vence el ' + fecha(l.vence)),
    l.descuento_sugerido_pct ? h('span', { className: 'badge b-wn' }, `Sugerido: ${l.descuento_sugerido_pct}% de descuento`) : '')),
  `Nada vence en los próximos ${config.vencimiento_aviso_dias} días.`);
  $('r-vencen-titulo').textContent = `Lotes que vencen en ${config.vencimiento_aviso_dias} días`;
}

// --- API ---

const ALCANCES = { lectura: 'Solo lectura', pedidos: 'Lectura y pedidos', reservas: 'Lectura y reservas' };
const cuando = iso => new Date(iso).toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short', hourCycle: 'h23' });

async function verApi() {
  const claves = await leer('/api-keys');
  lista('claves', claves.map(c => h('div', { className: 'fila' },
    h('span', { className: 'nombre' },
      h('strong', {}, c.nombre),
      h('span', { className: 'muted desc' }, c.ultimo_uso ? 'Último uso: ' + cuando(c.ultimo_uso) : 'Sin usar')),
    h('span', { className: 'mono' }, c.pista),
    h('span', { className: 'muted' }, ALCANCES[c.alcance]),
    h('span', { className: 'badge ' + (c.revocada ? 'b-ne' : 'b-ok') }, c.revocada ? 'Revocada' : 'Activa'),
    c.revocada ? '' : boton('Revocar', async () => {
      if (!confirm(`Lo que use la clave "${c.nombre}" va a dejar de funcionar. ¿Revocarla?`)) return false;
      await adm(`/api-keys/${c.id}/revoke`);
    }, 'btn-dg-o'))), 'Todavía no hay claves.');
}

// --- Configuración ---

// Lista editable: una fila por elemento, con un campo por columna, Quitar y Agregar.
// columnas: [clave, etiqueta, atributos del input]. `valores()` devuelve los elementos cargados.
function listaEditable(id, columnas, textoAgregar) {
  const filas = h('div', {});
  const campo = ([clave, etiqueta, attrs], valor) => {
    if (attrs.opciones) { // lista desplegable: el valor es la posicion de la opcion
      const sel = h('select', {}, ...attrs.opciones.map((texto, i) => h('option', { value: i, selected: i === (valor ?? 0) }, texto)));
      sel.dataset.clave = clave;
      sel.setAttribute('aria-label', etiqueta);
      return sel;
    }
    const input = h('input', { ...attrs, ...(attrs.type === 'checkbox' ? { checked: !!valor } : { value: valor ?? '' }) });
    input.dataset.clave = clave;
    if (attrs.type === 'checkbox') return h('label', { className: 'tilde' }, input, etiqueta);
    input.setAttribute('aria-label', etiqueta);
    input.placeholder = etiqueta;
    return input;
  };
  const agregar = (item = {}) => {
    const fila = h('div', { className: 'fila-config' }, ...columnas.map(c => campo(c, item[c[0]])));
    fila.append(h('button', { className: 'btn btn-sm', type: 'button', onclick: () => fila.remove() }, 'Quitar'));
    filas.append(fila);
  };
  $(id).replaceChildren(filas, h('button', { className: 'btn btn-sm', type: 'button', onclick: () => agregar() }, textoAgregar));
  return {
    poner: items => { filas.replaceChildren(); items.forEach(agregar); },
    valores: () => [...filas.children].map(f => Object.fromEntries([...f.querySelectorAll('input, select')].map(i =>
      [i.dataset.clave, i.type === 'checkbox' ? i.checked : i.type === 'number' || i.tagName === 'SELECT' ? Number(i.value) : i.value.trim()]))),
  };
}
const NOMBRE = { required: true, maxLength: 30 };
const cMedios = listaEditable('c-medios', [['nombre', 'Medio de pago', NOMBRE]], 'Agregar medio de pago');
const cDietas = listaEditable('c-dietas', [['nombre', 'Restricción', NOMBRE], ['detalle', 'Pide detalle', { type: 'checkbox' }]], 'Agregar restricción');
const cDescuentos = listaEditable('c-descuentos', [
  ['dias', 'Faltan hasta (días)', { type: 'number', min: 0, max: 365, required: true }],
  ['pct', 'Descuento (%)', { type: 'number', min: 0, max: 100, required: true }]], 'Agregar escalón');
const cHorarios = listaEditable('c-horarios', [
  ['dia', 'Día', { opciones: ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'] }],
  ['desde', 'Desde', { type: 'time', required: true }], ['hasta', 'Hasta', { type: 'time', required: true }]], 'Agregar horario');
const NUMEROS = ['reserva_cupo_personas', 'reserva_intervalo_min', 'reserva_max_personas', 'reserva_dias_adelante', 'max_cantidad', 'max_lineas', 'cocina_aviso_min', 'cocina_demora_min', 'reserva_turno_min',
  'reserva_aviso_min', 'reserva_espera_min', 'vencimiento_aviso_dias'];

async function verConfig() {
  const o = await leer('/options');
  const f = $('f-config');
  for (const clave of ['nombre_local', 'moneda', ...NUMEROS]) f[clave].value = o[clave];
  cMedios.poner(o.medios_de_pago.map(nombre => ({ nombre })));
  cDietas.poner(o.dietas);
  cDescuentos.poner(o.descuentos_vencimiento);
  cHorarios.poner(o.reserva_horarios);
  f.reserva_online.checked = o.reserva_online;
  f.reserva_webhook_url.value = o.reserva_webhook_url;
  $('c-enlace').href = '/reservar.html';
  $('c-enlace').textContent = location.origin + '/reservar.html';
}

$('f-config').onsubmit = e => {
  e.preventDefault();
  const f = e.target;
  $('config-ok').hidden = true;
  hacer(async () => {
    const guardado = await adm('/options', {
      nombre_local: f.nombre_local.value.trim(),
      moneda: f.moneda.value.trim().toUpperCase(),
      ...Object.fromEntries(NUMEROS.map(n => [n, Number(f[n].value)])),
      medios_de_pago: cMedios.valores().map(m => m.nombre),
      dietas: cDietas.valores(),
      descuentos_vencimiento: cDescuentos.valores(),
      reserva_horarios: cHorarios.valores(),
      reserva_online: f.reserva_online.checked,
      reserva_webhook_url: f.reserva_webhook_url.value.trim(),
    }, 'PUT');
    usarConfig(guardado);
    $('config-ok').hidden = false;
  });
};

// --- Pestañas y formularios fijos ---

const VISTAS = { menu: verMenu, stock: verStock, mesas: verMesas, usuarios: verUsuarios, reportes: verReportes, api: verApi, config: verConfig };
const cargar = () => VISTAS[tab]();

function mostrar(cual) {
  tab = cual;
  for (const b of $('tabs').children) {
    b.classList.toggle('btn-p', b.dataset.tab === tab);
    $('t-' + b.dataset.tab).hidden = b.dataset.tab !== tab;
  }
  $('qr').hidden = true;
  $('clave-nueva').hidden = true;
  return hacer(cargar);
}
for (const b of $('tabs').children) b.onclick = () => { location.hash = b.dataset.tab; };
const deLaDireccion = () => mostrar(SECCIONES.some(([id]) => '#' + id === location.hash) ? location.hash.slice(1) : 'menu');
addEventListener('hashchange', deLaDireccion);

alEnviar('f-categoria', d => adm('/categories', { name: d.name, position: Number(d.position) }));
alEnviar('f-producto', d => adm('/products', {
  category_id: Number(d.category_id), name: d.name, description: d.description, price_cents: Math.round(d.precio * 100),
}));
alEnviar('f-insumo', d => adm('/ingredients', d));
alEnviar('f-usuario', d => adm('/users', d));
alEnviar('f-clave', async d => {
  const clave = await adm('/api-keys', d);
  $('clave-nombre').textContent = clave.nombre;
  $('clave-valor').textContent = clave.clave;
  $('clave-nueva').hidden = false;
});
alEnviar('f-mesa', async d => {
  const mesa = await adm('/tables', { name: d.name, seats: Number(d.seats) });
  await mostrarQr(mesa.nombre, mesa.token_qr);
});

$('qr-imprimir').onclick = () => print();
$('qr-cerrar').onclick = () => { $('qr').hidden = true; };

await iniciar(['admin']);
await deLaDireccion();
