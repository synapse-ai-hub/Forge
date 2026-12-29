---
name: docx
description: "Crear, leer, editar y manipular documentos de Word (.docx) y plantillas (.dotx): generar documentos con formato (encabezados, tablas de contenido, tablas, listas, imágenes, números de página, membretes), extraer o reorganizar contenido, buscar y reemplazar, cambios rastreados y comentarios. No usar para PDFs, planillas de cálculo ni Google Docs."
triggers: Word doc, word document, .docx, .dotx, documento de Word, plantilla de Word, reporte, memo, carta, informe, cambios rastreados, comentarios, buscar y reemplazar
license: Complete terms in LICENSE.txt
metadata:
  adapted-from: "Anthropic docx skill (github.com/anthropics/skills), Apache-2.0"
  modified-by: "SYNAPSE AI SAS for synapseForge - see NOTICE in this folder"
---

# Creación, edición y análisis de DOCX


Un `.docx` es un archivo ZIP de archivos XML. Elige tu enfoque según la tarea:

| Tarea | Enfoque |
|---|---|
| **Crear** un documento nuevo | Escribir un script de `docx` (npm) — ver detalles a continuación |
| **Editar** un documento existente | descomprimir → editar `word/document.xml` → `zip` (docx-js no puede abrir archivos existentes) |
| **Leer** contenido | `pandoc -t markdown file.docx` |

> Ejecutá los scripts Python de esta skill con la tool `script`, pasando la ruta relativa dentro de `scripts/` (ej. `merge_runs.py`, `office/validate.py`) y los argumentos en `args`. Los archivos que reciben como argumento van siempre con su **ruta absoluta real**: la del archivo con el que estás trabajando (nunca una ruta fija de ejemplo). Lo que no es un script de la skill (crear con JS/Node, `npm install`, `pandoc`) va con la tool `shell`.

## Templates

Si tu contexto trae una sección **Templates** (lista de templates disponibles), revisala antes de escribir el documento. Si hay uno que aplica al pedido, **cargalo con la tool `template`** pasando su nombre (sin extensión) y usalo como fuente de estilo: el template es un YAML con `description`, `tipo`, `fuente`, `tamano_fuente`, `colores`, `pagina`, `header`, `footer`, `secciones` y `variables`.

Mapeo YAML → docx-js:

| Clave YAML | En docx-js |
|---|---|
| `fuente` | `run.font` de `styles.default.document` y de cada nivel de encabezado |
| `tamano_fuente` | `run.size` en half-points (11pt → 22) |
| `colores.texto` | `run.color` de `styles.default.document` |
| `colores.h1` / `h2` / `h3` | `run.color` de `heading1` / `heading2` / `heading3` |
| `colores.resaltado` | `color` de los `TextRun` resaltados (los que en el contenido van como `**...**`) |
| `pagina.tamano` | `page.size` (A4 = 11906 × 16838 DXA) |
| `pagina.margenes_mm` | `page.margin.{top, bottom, left, right}` (mm × 56.7 ≈ DXA) |
| `header.texto` / `footer.texto` | `headers.default` / `footers.default` de la sección |
| `header.alto_mm` / `footer.alto_mm` | alto de la banda del header / footer |
| `header.logo.src` + `alto_mm` | `ImageRun` en el header con `transformation.height` según `alto_mm` y `type` (`png`/`jpg`); si `src` es data URI base64, decodificalo a Buffer; si es URL, descargala con `shell` |
| `secciones` | los encabezados fijos, en ese orden y con el nivel de su `tipo` (`h1` → `HeadingLevel.HEADING_1`, `h2` → `HEADING_2`, etc.) |
| `variables` | los placeholders `{nombre}` que el template espera; completalos con el contenido del documento |

Reglas:

- El template manda sobre el estilo: si define fuente, tamaño, color, página o márgenes, usá esos valores y no los por defecto.
- Las `secciones` del template van en el documento en ese orden; el contenido variable va debajo de cada una.
- Las claves ausentes se resuelven con los valores por defecto del documento; no las inventes a partir del template.
- Si no hay template que aplique al pedido, creá el documento sin template.

## Crear con docx-js — trampas comunes

`docx` está preinstalado en el proyecto — no ejecutes `npm install` primero. La ruta la **averiguás**, no la supongas: llamá a la tool `script` (skill `docx`, script `docx_path.py`, sin args); imprime la ruta absoluta de la carpeta del módulo, con `/`. Escribí el archivo `.js` en el workspace y requerilo por esa ruta absoluta:

```js
const docx = require("<ruta que imprimió docx_path.py>");
```

Ejecutalo con la tool `shell` (`node archivo.js`). Solo si `docx_path.py` falla (módulo no encontrado) o ese require falla: `npm install docx` con `shell` y volvé a `require('docx')`. El modelo conoce la API; estas son las trampas:

- **El tamaño de página por defecto es A4.** Para US Letter configurá `page: { size: { width: 12240, height: 15840 } }` (DXA; 1440 = 1″).
- **Horizontal (landscape):** pasá dimensiones verticales y `orientation: PageOrientation.LANDSCAPE` — docx-js invierte ancho/alto internamente.
- **Las tablas necesitan anchos dobles:** configurá `columnWidths` en la tabla Y `width` en cada celda, ambos en `WidthType.DXA` (PERCENTAGE se rompe en Google Docs). Los anchos de columna deben sumar el ancho de la tabla.
- **Sombreado de tabla:** usá `ShadingType.CLEAR`, nunca `SOLID` (se renderiza negro).
- **Listas:** nunca insertes `•` literalmente; usá una configuración de `numbering` con `LevelFormat.BULLET`.
- **`ImageRun` requiere `type:`** (`"png"`, `"jpg"`, …).
- **`PageBreak` debe ir dentro de un `Paragraph`.**
- **Nunca uses `\n`** — usá elementos `Paragraph` separados.
- **Encabezados:** estilá cada nivel que uses (`title`, `heading1`, `heading2`…) en `styles.default`: `heading1: { run: { font: "Arial", size: 32, bold: true }, paragraph: { spacing: { before: 240, after: 120 }, keepNext: true } }`. Cada nivel necesita su propia fuente (incluso con una fuente por defecto del documento), `before` y `after` (aunque sean 0) y `keepNext`: los estilos integrados no definen ninguno de ellos.
- **TOC:** los encabezados deben usar los `HeadingLevel.*` integrados; los estilos de encabezado personalizados necesitan `outlineLevel` configurado o no aparecerán.
- **No uses una tabla como regla horizontal** — usá un borde inferior de párrafo en su lugar.
- **Puntos conductores / alineado a la derecha en la misma línea:** usá `PositionalTab` (`alignment: PositionalTabAlignment.RIGHT`, `leader: PositionalTabLeader.DOT`) dentro de un `TextRun`, no `.` literales ni relleno con espacios.

## Verificar la salida

Después de escribir un `.docx`, renderizalo y míralo. Todo con la tool `script` (skill `docx`):

1. `office/pack.py` — args `<ruta absoluta de output.docx> <ruta absoluta de output.docx>`: reescribe el paquete sin entradas de carpeta (Word ha rechazado un archivo que las tiene al abrirse mediante un servicio de coedición en la nube).
2. `office/soffice.py` — args `--headless --convert-to pdf <ruta absoluta de output.docx>`: el PDF queda al lado del `.docx`.
3. `office/pdf2jpg.py` — args `<ruta absoluta de output.pdf> <ruta absoluta de la carpeta de salida> --dpi 100`: escribe un JPG por página (`page-1.jpg`…, numerados al ancho del total de páginas) e imprime la ruta de cada uno; luego leé esas imágenes.

## Editar documentos existentes

Los archivos `.doc` heredados deben convertirse primero con la tool `script` (skill `docx`, script `office/soffice.py`, args `--headless --convert-to docx <ruta absoluta de file.doc>`).

Descomprimí con la tool `script` (skill `docx`, script `office/unpack.py`, args `<ruta absoluta de doc.docx> <ruta absoluta de unpacked/>`) — extracción segura: no `unzip`, que restaura symlinks y los docx de terceros no son confiables.

Fusioná los runs fragmentados con la tool `script` (skill `docx`, script `merge_runs.py`, args `<ruta absoluta de unpacked/>`) para que el texto sea localizable, editá `unpacked/word/document.xml` en el lugar — NO reformatees ni imprimas con sangría — y rezipá con la tool `script` (skill `docx`, script `office/pack.py`, args `<ruta absoluta de unpacked/> <ruta absoluta de out.docx>`).

Validá con la tool `script` (skill `docx`, script `office/validate.py`, args `<ruta absoluta de out.docx> --original <ruta absoluta de doc.docx>`; chequeos XSD, `--auto-repair` corrige problemas comunes). ¿Redlining? Agregá `--author "<el nombre bajo el que hiciste el redline>"` para verificar que cada edición esté rastreada.

Word divide el texto en muchos runs `<w:r>` (ids de revisión, marcadores de corrección ortográfica), así que una frase que ves en el documento a menudo no existe como string contiguo en el XML. `merge_runs.py` fusiona runs adyacentes con formato idéntico en `word/document.xml` sin cambiar el contenido ni el renderizado; también acepta un `.docx` directamente (tool `script`, script `merge_runs.py`, args `<ruta absoluta de doc.docx> -o <ruta absoluta de merged.docx>`).

**Cambios rastreados:** al hacer redline, validá con `--author "<el nombre bajo el que hiciste el redline>"` (necesita `--original`) — reporta cualquier texto que cambiaste sin un `<w:ins>`/`<w:del>` alrededor, lo cual es fácil de hacer por accidente e invisible en la vista aceptada. Envolvé los runs en `<w:ins>`/`<w:del>` con atributos `w:id`, `w:author`, `w:date`. Dentro de `<w:del>`, el elemento de texto es `<w:delText>`, no `<w:t>`. Una marca de párrafo eliminada (`<w:pPr><w:rPr><w:del w:id=".." w:author=".." w:date=".."/></w:rPr></w:pPr>`) significa "fusioná este párrafo con el siguiente" — así que eliminar un párrafo por completo es eso más un `<w:del>` alrededor de cada run. El `<w:del/>` debe ir antes que los otros hijos del rPr; su orden está impuesto por el esquema.

Para producir una copia limpia con todos los cambios rastreados aceptados: tool `script`, script `accept_changes.py`, args `<ruta absoluta de in.docx> <ruta absoluta de out.docx>`.

Aceptar una marca de párrafo eliminada debería unir ese párrafo con el de abajo, así que un párrafo cuyos runs están *todos* eliminados desaparece. Word hace esto; `accept_changes.py` y `pandoc --track-changes=accept` no siempre. Ambos fallan de la misma manera — quitan el texto eliminado pero dejan el párrafo vaciado atrás, lo que se lee como una viñeta vacía extraviada cuando estaba numerada automáticamente:

- `pandoc --track-changes=accept` nunca une los párrafos.
- `accept_changes.py` (LibreOffice) los une correctamente, excepto cuando el párrafo eliminado está seguido por un párrafo espaciador vacío.

Una viñeta vacía en cualquiera de las dos vistas es un artefacto de esa vista, no un defecto del documento. Verificá las eliminaciones de párrafo en el XML.

## Comentarios

Los comentarios requieren seis archivos interconectados. Usá el helper — modo directorio cuando también vayas a editar `document.xml` (ahorra un ciclo de unzip/rezip), modo directo sobre `.docx` en caso contrario:

Tool `script`, script `comment.py`:

- Contra un directorio ya descomprimido (preferido cuando además colocás marcadores): args `<ruta absoluta de unpacked/> "Fees & expenses cap is too low"`; para responder un comentario: `<ruta absoluta de unpacked/> "Agreed" --parent 0`.
- Contra un `.docx` directamente: args `<ruta absoluta de contract.docx> "This cap is too low" -o <ruta absoluta de annotated.docx>`.

El script escribe `comments.xml`, `commentsExtended.xml`, `commentsIds.xml`, `commentsExtensible.xml`, las relaciones y las sobrescrituras de content-type. Los IDs de comentario se asignan automáticamente. Luego imprime el snippet `<w:commentRangeStart>`/`<w:commentRangeEnd>`/`<w:commentReference>` para agregar a `word/document.xml` de modo que el comentario se ancle a texto específico — hasta que coloques esos marcadores, el comentario existe pero no es visible.

## Dependencias

`docx` (npm, preinstalado — instalalo solo si `require('docx')` falla) · `pandoc` · LibreOffice (`soffice`, para convertir a PDF y aceptar cambios rastreados) · `pypdfium2` (Python, para renderizar el PDF a JPG)
