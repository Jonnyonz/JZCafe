// Tema claro u oscuro, antes de pintar (por eso no es un modulo). La misma clave que el resto de la Suite.
document.documentElement.dataset.theme = localStorage.getItem('jz_theme')
  ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
