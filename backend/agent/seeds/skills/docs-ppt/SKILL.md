---
name: docs-ppt
description: Crear presentaciones PowerPoint (.pptx) con la tool docs_create (format pptx) con diapositiva de título, una diapositiva por sección, bullets, tablas e imágenes embebidas. Usar cuando el usuario pide una presentación, deck o slides.
triggers: pptx, powerpoint, presentación, deck, slides, diapositivas
---

# Presentaciones PPTX con docs_create

Creá la presentación llamando a la tool `docs_create` con `format` en `pptx`. La tool genera un deck 16:9 (13.333" × 7.5", márgenes de 0.5"): diapositiva de título + una diapositiva por sección, con bullets, tablas e imágenes embebidas. El template (si se pasa) aporta fuentes y colores; no hay layout paginado.

## Contrato de la tool

- `content` (string): `title` o el primer `# ` es la diapositiva de título; cada `## ` abre una diapositiva; `- ` son bullets; `### ` es bullet destacado; las tablas markdown generan su propia diapositiva de tabla; `![alt](src)` embebe imágenes.
- `output_path` (string): ruta absoluta terminada en `.pptx`, directorio existente.
- `title` (string, opcional): título de la diapositiva inicial.
- `template` (string, opcional): template de presentación permitido; aporta fuente y colores.
- La tool verifica reabriendo el deck (título y primer texto presentes en alguna diapositiva).

## Estructura del contenido

- Un mensaje por diapositiva. Título de sección corto, sin punto final.
- Bullets cortos: una idea por bullet, máximo ~15 palabras. Si no entra, dividí en dos diapositivas.
- `### ` solo para destacar un punto dentro de la diapositiva, no como subtítulo suelto.
- Toda diapositiva debería tener algo visual: bullets con imagen, o tabla. Evitá secciones vacías (un `## ` sin contenido genera una diapositiva solo con título).
- Intercalá formatos según la sección: no repitas bullets en todas si hay datos para tabla o una imagen que mostrar.

## Imágenes

- Markdown completo `![alt](src)` con `src` URL, ruta absoluta local o data URI. Nunca nombres sueltos ni rutas parciales.
- La tool ajusta cada imagen a la caja disponible de la diapositiva conservando proporción: nunca desborda, pero una imagen muy alta se achica. Para una imagen protagonista, ponela en su propia sección con poco texto.
- Un ítem que es solo una imagen no genera bullet vacío.
- Si una imagen no se resuelve, la tool la omite y sigue: verificá los `src` antes de crear y no des por buena una diapositiva que debía llevar imagen.

## Tablas

- Cada tabla markdown va a su propia diapositiva, con el título de la sección actual.
- Primera fila = encabezado. Tablas cortas (≤ 6 filas): una tabla larga no se pagina sola.
- Si la tabla es grande, dividila en dos secciones con títulos distintos.

## Template

- Si hay un template de presentación permitido, pasalo en `template`.
- Si no estás seguro de cuál usar, revisá los disponibles con la tool `template` y elegí.

## Referencias

- `references/estructura-del-deck.md` — mapeo contenido→diapositivas, secciones, diapositivas vacías y orden del deck.
- `references/imagenes-y-tablas.md` — ajuste de imágenes, tipos de `src`, límites de tablas y cómo dividirlas.
- `references/diseno-y-qa.md` — tipografías, espaciado, reglas de diseño y checklist de QA visual.
