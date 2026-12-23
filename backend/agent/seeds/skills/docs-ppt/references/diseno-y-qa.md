# Referencia: diseño y QA (PPTX)

## Tipografía y tamaños

- Título de diapositiva: grande y en negrita (h1 del template o ~28pt por defecto).
- Bullets: ~18pt. Por eso el límite práctico es ~15 palabras por bullet: más texto desborda la caja.
- Celdas de tabla: ~14pt.
- El template (si se pasa) define fuente y colores de título/texto; sin template se usan valores por defecto legibles. No pidas fuentes exóticas en el contenido: la fuente la define el template, no el texto.
- Títulos sin punto final. Bullets sin punto final salvo que sean frases completas.

## Espaciado

- Márgenes de 0.5" garantizados por la tool: el contenido nunca toca el borde.
- Dejá aire: una diapositiva con 3 bullets cortos se lee mejor que una con 10. Si una sección tiene mucho contenido, dividila en dos diapositivas.
- No repitas el mismo formato en todas las diapositivas si el contenido permite variar (bullets, tabla, imagen).

## Reglas de diseño del contenido

- Un mensaje por diapositiva: si el título necesita una coma para explicarse, son dos diapositivas.
- Bullets cortos: una idea por bullet. Nada de párrafos pegados en un bullet.
- Toda diapositiva debería tener algo visual (bullets + imagen, o tabla). Evitá diapositivas solo con título y sin contenido.
- No centres el cuerpo: los bullets van a la izquierda (la tool ya los alinea así).
- Nada de texto decorativo: sin barras de color, sin líneas bajo los títulos, sin fondos inventados en el contenido. La identidad visual la aporta el template.

## QA visual (antes de entregar)

La tool verifica título y contenido por reapertura, pero el QA visual es del contenido que vos escribís:

1. Un mensaje por diapositiva; ningún título con punto final.
2. Bullets cortos (≤ ~15 palabras); nada de párrafos pegados en un bullet.
3. Ninguna sección `## ` vacía (diapositiva solo con título).
4. Imágenes con `src` completo y resoluble; diapositivas con imagen no quedan vacías.
5. Tablas cortas con encabezado; si una tabla supera ~6 filas, dividila.
6. Variedad: no todas las diapositivas con el mismo formato si el contenido permite intercalar tabla/imagen/bullets.
7. `output_path` termina en `.pptx`, ruta absoluta, directorio existente.
8. Si la tool devolvió error de verificación, corregí el contenido y reintentá una vez.

## Errores frecuentes

- `output_path` sin extensión `.pptx` o con directorio inexistente: la tool lo rechaza.
- Imagen con `src` parcial: no se resuelve y la diapositiva queda sin imagen (la tool avisa en el log, no corta).
- Sección `## ` sin contenido: diapositiva vacía con solo el título.
- Tabla gigante en una sola diapositiva: se achica o desborda; dividila en secciones.
