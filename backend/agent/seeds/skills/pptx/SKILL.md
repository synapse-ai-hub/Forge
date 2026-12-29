---
name: pptx
description: "Crear, leer, editar y analizar presentaciones de PowerPoint (.pptx) y plantillas (.potx): armar decks y pitch decks con pptxgenjs (temas, layouts, secciones, gráficos, notas del orador), extraer texto, editar o combinar slides, usar una plantilla como base y validar el resultado. No usar para documentos de Word, PDFs ni planillas de cálculo."
triggers: deck, slides, diapositivas, presentación, pitch deck, archivo .pptx, archivo .potx, crear una presentación, leer o extraer texto de un .pptx, editar una presentación, combinar o dividir slides, plantilla de PowerPoint, layout, notas del orador, comentarios
license: Complete terms in LICENSE.txt
metadata:
  adapted-from: "Anthropic pptx skill (github.com/anthropics/skills), Apache-2.0"
  modified-by: "SYNAPSE AI SAS for synapseForge - see NOTICE in this folder"
---

# Creación, edición y análisis de PPTX


Un `.pptx` es un archivo ZIP de archivos XML. Elegí tu enfoque según la tarea:

| Tarea | Enfoque |
|---|---|
| **Crear** un deck nuevo | Escribir un script de `pptxgenjs` — ver trampas abajo — y construirlo como [deck estructurado](#decks-estructurados) salvo que el usuario pida uno descartable |
| **Editar** un deck existente, o construir desde una plantilla | descomprimir → editar `ppt/slides/slideN.xml` → empaquetar |
| **Leer** contenido | `slide_text.py` (un bloque por slide bajo marcadores `<!-- Slide number: N -->`); grilla visual: `thumbnail.py` |

## Scripts

> Ejecutá los scripts de esta skill con la tool `script`, pasando la ruta relativa dentro de `scripts/` (ej. `slide_text.py`, `office/validate.py`) y los argumentos en `args`. Los archivos que reciben como argumento van siempre con su **ruta absoluta real**: la del archivo con el que estás trabajando (nunca un nombre relativo ni una ruta de ejemplo).
>
> La tool `script` sólo ejecuta archivos de `scripts/` de esta skill, y su directorio de trabajo es esa misma carpeta `scripts/`: una ruta relativa de salida terminaría ahí. Por eso **todas las rutas de entrada y salida van absolutas**.
>
> Lo que no es un script de la skill va con la tool `shell`: tu `.js` de `pptxgenjs` escrito en el workspace y ejecutado con `node archivo.js`, tu `.py` propio ejecutado con `python archivo.py`, y `npm install` sólo como fallback.
>
> El artefacto final es el `.pptx` (o `.potx`) en la ruta absoluta que indiques; al editar, la salida queda junto al archivo de entrada o donde la pida el usuario, nunca dentro de `scripts/`.

| Script | Args | Qué hace |
|---|---|---|
| `slide_text.py` | `<ruta abs deck.pptx\|.potx>` | Título, texto, tablas, datos de gráficos (gráficos de dispersión y burbuja: solo nombres de series), texto alternativo de imágenes y notas del orador de cada slide, como markdown. También lee `.potx` |
| `thumbnail.py` | `<ruta abs deck.pptx> [prefix]` | Grilla etiquetada de cada slide, para elegir layouts de plantilla. Solo `.pptx`. Pasá `prefix` — por defecto es `thumbnails`, que sobreescribe las grillas de cualquier otro deck hecho en el mismo directorio; si es relativo se resuelve junto al `.pptx` de entrada |
| `add_slide.py` | `<dir unpacked o ruta abs deck.pptx> <slide2.xml> [--after slideN.xml] [-o <ruta abs out.pptx>]` | Duplica un slide (o un `slideLayoutN.xml`) con toda la contabilidad del paquete. También acepta un `.pptx` directo con `-o` |
| `clean.py` | `<ruta abs unpacked/>` | Elimina slides, media y rels que ya no estén referenciados. Corré **después** de que `<p:sldIdLst>` esté final |
| `apply_theme.js` | `<ruta abs deck.pptx> <ruta abs theme.json> [<ruta abs out.pptx>]` | Escribe los colores y el nombre de `THEME` (escapados para XML) en el tema del deck, para [decks estructurados](#decks-estructurados). Ejecutalo con la tool `script` después de escribir el `.pptx`; también es módulo Node (`require` del archivo `.js` de esta skill) |
| `office/validate.py` | `<ruta abs deck.pptx> [--original <ruta abs src.pptx>]` | Chequeos de esquema, relaciones, content-type, gráficos y slides; cada fallo nombra su corrección. Pasá `--original` para cualquier deck derivado de una plantilla — baselínea los chequeos de esquema contra la plantilla, así los errores XSD propios de la plantilla no se leen como tuyos |
| `office/soffice.py` | `--headless --convert-to pdf <ruta abs deck.pptx>` | Wrapper de LibreOffice; deja el PDF junto al archivo de entrada (`--outdir`) |
| `office/unpack.py` | `<ruta abs deck.pptx> <ruta abs unpacked/>` | Descompresión segura (rechaza symlinks y rutas que escapan del destino) |
| `office/pack.py` | `<ruta abs unpacked/> <ruta abs out.pptx>` | Reempaqueta sin entradas de carpeta |
| `office/pdf2jpg.py` | `<ruta abs output.pdf> <ruta abs carpeta de salida> [--dpi 150]` | Un JPG por página (`page-1.jpg`…, numerados al ancho del total) e imprime cada ruta |

## Crear con pptxgenjs — trampas comunes

`pptxgenjs` está preinstalado — no ejecutes `npm install` primero. Escribí el script en el workspace y requerilo por la ruta del proyecto, que llega en la variable de entorno `SYNAPSE_PROJECT_ROOT` (usá `/`): `const PptxGenJS = require(process.env.SYNAPSE_PROJECT_ROOT + "/backend/node_modules/pptxgenjs");` (lo mismo para `sharp`, `react`, `react-dom` y `react-icons`). Ejecutalo con la tool `shell` (`node archivo.js`). Solo si ese require falla: `npm install pptxgenjs` con la tool `shell` y volvé a `require('pptxgenjs')`. El modelo conoce la API; estas son las trampas:

- **Configurá `pres.layout` antes de agregar slides.** El canvas por defecto es `LAYOUT_16x9` = **10" × 5.625"**, no 13.3" de ancho. Las coordenadas más allá del borde se escriben, no se recortan — la forma simplemente no está en el slide. (`LAYOUT_WIDE` es 13.3" × 7.5".)
- **Colores hex: nunca `#`, nunca 8 dígitos.** `color: "FF0000"`. Tanto `"#FF0000"` como alfa integrado en el hex (`"00000020"`) **corrompen el archivo**. Para translucidez: `transparency: 0-100` en rellenos e imágenes, `opacity: 0.0-1.0` en sombras — cada uno se ignora silenciosamente en el otro.
- **pptxgenjs muta los objetos de opciones en el lugar** (convierte valores a EMU en el primer uso). Nunca compartas un objeto `shadow`/opciones entre dos llamadas `add*` — construí un objeto nuevo cada vez.
- **El `offset` de la sombra debe ser ≥ 0** — un offset negativo corrompe el archivo. Para proyectar una sombra hacia arriba, usá `angle: 270` con un offset positivo.
- **`letterSpacing` se ignora silenciosamente** — la opción real es `charSpacing`.
- **Listas:** `bullet: true` en cada ítem, nunca un `•` literal (renderiza viñetas dobles). Configurá `breakLine: true` en cada ítem del array excepto el último. Separá los párrafos con viñeta con `paraSpaceAfter`, no con `lineSpacing` (genera espacios enormes).
- **Un `new pptxgen()` por archivo de salida** — nunca reutilices una instancia.
- **`rectRadius` solo funciona en `ROUNDED_RECTANGLE`**, no en `RECTANGLE`.
- **No se soportan rellenos con gradiente** — usá una imagen de gradiente como fondo en su lugar.
- **Cada llamada a `addText` sin un `placeholder` necesita `isTextBox: true`** — sin eso, la forma carece de `txBox="1"`, así los lectores de pantalla anuncian el texto como "gráfico" en lugar de cuadro de texto. Sin cambio visual.
- **Los cuadros de texto tienen padding interno integrado** — configurá `margin: 0` siempre que el texto deba alinearse con una forma, línea o ícono en la misma x.
- **Las notas del orador van en `slide.addNotes("...")`** (texto plano, una vez por slide), nunca en un cuadro de texto sobre el slide.
- **Mantené los gráficos nativos.** Usá `addChart()` para todo lo que PowerPoint pueda graficar (pasá un array de `{type, data, options}` para combos). Para funcionalidades nativas de PowerPoint que la biblioteca no expone (líneas de tendencia, barras de error), calculá las series extra vos mismo o post-procesá el OOXML generado — no recurras a una imagen renderizada. Solo los tipos de gráfico para los que PowerPoint no tiene forma nativa (Sankey, red, cuerdas) van como imágenes.
- **Los gráficos por defecto se renderizan pelados** — sin título, sin etiquetas de datos, paleta anticuada. Configurá `showTitle` + `title`, `showValue: true` + `dataLabelPosition`, `chartColors: [...]` de tu paleta, y silenciá el marco (`catAxisLabelColor`/`valAxisLabelColor`, `valGridLine: { color, size }`, `catGridLine: { style: "none" }`, `showLegend: false` para una sola serie).
- **En un gráfico de barras o columnas apiladas, `dataLabelPosition` debe ser `ctr`, `inEnd` o `inBase`.** `outEnd` **corrompe el archivo**.
- **Una serie combo que usa `secondaryValAxis`/`secondaryCatAxis` necesita tanto `valAxes` como `catAxes` en las opciones del gráfico, con dos entradas cada uno.** Sin eso, pptxgenjs escribe *ids* de ejes que nunca declara, y PowerPoint **descarta ese gráfico** y reporta el archivo como corrupto. Suministrar solo `valAxes` no alcanza.
- **Después de `writeFile()`, corré `office/validate.py` con la tool `script` (arg `<ruta abs deck.pptx>`).** Reporta muchas de las fallas de gráficos y XML de slides que PowerPoint rechaza o repara, las dos de arriba entre ellas, y nombra la corrección de cada una. Corregilas en tu generador, no editando el XML empaquetado a mano.
- **Nunca reordenes los hijos de `<p:presentation>`.** pptxgenjs escribe `<p:notesMasterIdLst>` justo después de `<p:sldIdLst>` y apunta ambos masters a una parte de tema. PowerPoint lo lee feliz — mové el elemento y el mismo deck se vuelve inabrible.
- **Íconos:** renderizá `react-icons` a SVG (`ReactDOMServer.renderToStaticMarkup`), rasterizá con `sharp` a ≥256px, e insertá vía `addImage({ data: "image/png;base64," + buf.toString("base64") })` — el prefijo `image/png;base64,` es requerido (`react-icons`, `react`, `react-dom` y `sharp` están preinstalados — `npm install react-icons react react-dom sharp` solo si un require falla).
- **`defineSlideMaster()` crea un slide *layout*, no un master** — un `slideLayoutN.xml` por llamada, bajo un único master que no podés cambiar. Llamalos layouts cuando hables con el usuario.
- **`pres.company` y un `title` de `defineSlideMaster()` se escriben en el XML sin escapar** — un `&` en cualquiera de los dos (`"Harrow & Sons"`) deja `docProps/app.xml` o el layout inparseable, y `validate.py` falla. Escribí `&amp;` ahí, y en el `masterName` correspondiente. `title`, `subject`, `author`, títulos de secciones, `objectName`, notas y texto de slide se escapan por vos.

### Decks estructurados

Un deck construido sobre un tema, layouts, placeholders y secciones puede reestilizarse en un solo lugar y editarse en PowerPoint sin pelear con él. Construí cada deck nuevo así salvo que el usuario pida uno descartable.

1. **Tema primero:** `const THEME = { name, headFontFace, bodyFontFace, colors: { dk1, lt1, dk2, lt2, accent1 … accent6, hlink, folHlink } }`, colores en hex. `pres.theme` toma las dos fuentes y nada más. No nombres ninguna fuente después de eso — los títulos toman la fuente de encabezado, el resto del texto la fuente de cuerpo — excepto en el texto de gráficos, que está hard-codeado a Arial: dale a sus opciones `*FontFace` el valor `"+mn-lt"` (fuente de cuerpo del tema; `"+mj-lt"` es la de encabezado).
2. **`const C = pres.SchemeColor` para cada color** — `C.text1`/`C.text2` son `dk1`/`dk2`, `C.background1`/`C.background2` son `lt1`/`lt2`. Estos toman solo hex, leídos de `THEME`: `valGridLine.color`, `catGridLine.color`, `shadow.color`, y en un gráfico de barras de una serie `invertedColors` o más de un `chartColors`. Un color de esquema ahí se escribe como `<a:srgbClr val="bg2"/>` sin quejarse, y siendo hex, no seguirán un cambio posterior de tema.
3. **Secciones:** `pres.addSection({ title })` justo antes del primer slide de esa sección, y después `sectionTitle` en cada `addSlide`. Un slide sin uno — o, cuando las secciones están todas declaradas de antemano, los slides de continuación auto-paginados de una tabla — caen en una sección suelta "Default-N".
4. **Un layout por marco de slide** (`defineSlideMaster()`): título, divisor de sección, solo título, gráfico + comentario, tabla; variantes oscura y clara si el diseño alterna. Las regiones de texto son placeholders con nombre que llevan posición, tamaño, peso y `color` — los placeholders de gráfico, imagen y tabla necesitan un `color` también, o el texto de prompt y los arrays de runs salen hard-codeados `000000`. El texto de pie, el logo y `slideNumber` van en el layout, nunca en un slide.
5. **Rellená por nombre:** `addSlide({ masterName, sectionTitle })`, después `addText("…", { placeholder: "title" })` sin posición, tamaño ni color — las opciones propias del placeholder ganan, y cualquier cosa que no configure (itálica, `align`, `fontFace`) igual aplica; estilá un run con `[{ text, options }]`. Un `placeholder` o `masterName` mal escrito falla silenciosamente (un cuadro de texto suelto en 0,0; el layout en blanco). Solo los placeholders `title`, `body` y `chart` se rellenan solo por nombre: `addImage({ placeholder })` toma la x e y del placeholder pero no su tamaño (una imagen de 1" × 1") — pasá `w`/`h` también. `addTable({ placeholder })` toma solo su x e y — siempre pasá `w`; cuando auto-pagina ignora el placeholder y se sale del slide, así que también pasá `x`, `y` y `autoPageSlideStartY` (lo mismo que `y`, o las páginas de continuación se disponen desde el margen superior), dale al layout un `margin` cuyo fondo despeje el pie, y llená los títulos de los slides de continuación vía `slide.newAutoPagedSlides`.
6. **Un layout es el marco, no el "layout" que Design Ideas quiere decir.** Tarjetas, íconos, callouts de estadísticas e imágenes se siguen componiendo slide por slide encima de él, en colores de esquema, cada uno con un `objectName` — toda Design Idea aplica, y la mayoría de los slides de contenido van sobre el layout de solo título.
7. **Escribí, después aplicá el tema:** `await pres.writeFile({ fileName: "<ruta abs deck.pptx>" })`, y después ejecutá la tool `script` (skill `pptx`, script `apply_theme.js`, args `<ruta abs deck.pptx> <ruta abs theme.json>`) con el `THEME` escrito como JSON en el workspace. pptxgenjs no puede escribir colores de tema: hasta que esto corre, los colores de esquema resuelven a la paleta estándar de Office. Lanza error, sin cambiar nada, ante un color de esquema en una opción solo-hex — corregí lo que nombra y reconstruí.

## Editar decks y plantillas existentes

Elegí layouts primero: `thumbnail.py` (tool `script`, skill `pptx`) con args `<ruta abs template.pptx> <prefijo nombrado según el deck>` escribe una grilla etiquetada de cada slide e imprime el/los archivo(s) que creó — `<prefijo>.jpg`, dividido en `<prefijo>-N.jpg` pasado 12 slides. **Siempre pasá ese segundo argumento, nombrado según el deck.** Por defecto es `thumbnails`, así que dos decks thumbneados en un directorio silenciosamente sobreescriben las grillas del otro — las del primero simplemente desaparecen (análisis de plantilla solo — QA visual necesita los renders a resolución completa de [Convertir a imágenes](#convertir-a-imágenes); solo acepta `.pptx`, así que copiá un `.potx` a un nombre `.pptx` primero). Usalo con `slide_text.py` para mapear cada sección de contenido a un slide de la plantilla, y variá los layouts — no pongas todas las secciones en el mismo slide de título-y-viñetas.

Flujo con las tools (primer argumento siempre ruta absoluta real):

1. Tool `script`, `office/unpack.py`, args `<ruta abs deck.pptx> <ruta abs unpacked/>` — descompresión segura.
2. Tool `script`, `add_slide.py`, args `<ruta abs unpacked/> slide2.xml --after slide2.xml` — duplicar un slide (o `slideLayoutN.xml`); imprime la ruta del nuevo slide.
3. Reordenar / borrar slides = editar `<p:sldIdLst>` en `ppt/presentation.xml`.
4. Tool `script`, `clean.py`, args `<ruta abs unpacked/>` — después de borrar: elimina slides, media, rels huérfanos.
5. Editar el contenido del slide en `ppt/slides/slideN.xml` (dentro de `unpacked/`).
6. Tool `script`, `office/pack.py`, args `<ruta abs unpacked/> <ruta abs out.pptx>` — reempaqueta sin entradas de carpeta; no uses `zip`/`unzip` del sistema.
7. Tool `script`, `office/validate.py`, args `<ruta abs out.pptx> --original <ruta abs deck.pptx>`.

- **Hacé todo el trabajo estructural — agregar, borrar, reordenar — antes de editar el contenido de ningún slide.** `add_slide.py` copia el archivo de slide verbatim, así que duplicar después de editar clona el contenido editado; y `clean.py` elimina cualquier slide que falte de `<p:sldIdLst>`, incluido uno que acabás de escribir.
- **Nunca copies un archivo de slide a mano** — `add_slide.py` hace cada registro que un slide nuevo necesita y reporta lo que creó (`Created ppt/slides/slide17.xml from slide2.xml`). También funciona directo sobre un archivo: `add_slide.py deck.pptx slide2.xml -o out.pptx` — **pasá `-o`, o reescribe el deck de entrada en el lugar.** Un slide duplicado todavía *referencia* las partes de gráfico/SmartArt/objeto embebido de su fuente en lugar de clonarlas, así que editar el gráfico de un slide cambia el del otro.
- **Si usás `python-pptx`**, tres cosas que no hará: duplicar un slide (su único punto de entrada es `add_slide(layout)`), preservar el formato a través de `text_frame.text = "..."` (eso colapsa el párrafo a un único run sin estilo — asigná `run.text` en su lugar), o leer el SVG/EMF que usa la mayoría del arte de plantilla (`add_picture` lanza `UnidentifiedImageError`).
- Los `.ppt` heredados deben convertirse primero con la tool `script` (skill `pptx`, script `office/soffice.py`, args `--headless --convert-to pptx <ruta abs file.ppt>`). Las plantillas `.potx` se descomprimen y empaquetan idénticamente — mantené la extensión `.potx` en la salida.
- Para reusar un ícono o imagen de la plantilla, duplicá un slide o layout que ya lo contenga.

Al rellenar una plantilla:

- Si scripteás una transformación XML, parseá con `defusedxml.minidom` — round-trippear OOXML por `xml.etree.ElementTree` reescribe prefijos de namespace y corrompe el deck.
- **Los slots de la plantilla ≠ los ítems fuente.** Si la plantilla muestra 4 miembros de equipo y tenés 3, eliminá el grupo entero del 4to miembro (imagen + cuadros de texto), no solo su texto — después chequeá visuales huérfanos en QA.
- Un `<a:p>` por ítem de lista — nunca concatenes ítems en un único párrafo. Copiá el `<a:pPr>` hermano para preservar el espaciado, y poné `b="1"` en el `<a:rPr>` de títulos, encabezados de sección y etiquetas inline (`Status:`, `Owner:`).
- Dejá que las viñetas hereden del layout; solo agregá `<a:buChar>`, `<a:buAutoNum>` (numerado) o `<a:buNone>` para sobrescribir — nunca un `•` literal en el texto.
- El texto con espacios al inicio o final necesita `xml:space="preserve"` en su `<a:t>`.

## Contenido y flujo del deck

- **Un mensaje por slide.** Un deck va tema por tema, mensaje por mensaje.
- **Una estructura común es la pirámide:** el mensaje principal al frente, un resumen ejecutivo que previsualiza las secciones, las secciones mismas, después una conclusión, usualmente con próximos pasos que actúan sobre los hallazgos.
- **Ajustá la estructura al tamaño del deck.** Un deck corto puede no necesitar introducción y conclusión; un deck largo puede necesitar divisores entre temas.
- **Construí hacia lo que el deck sirve:** una decisión, consenso, una celebración, resolver un desacuerdo o abrir una discusión.
- **Construí para cómo se va a usar.** Un deck en vivo lleva narración y posiblemente discusión; un pre-read tiene que llevar toda la narrativa por sí mismo. Una audiencia ejecutiva en una reunión en vivo necesita pocas palabras y slides altamente visuales. Slides detallados y con mucho texto a veces son correctos para expertos en la materia o para un deck leído offline. Los reportes analíticos se apoyan en gráficos y tablas.
- **Dimensionalo al habla:** alrededor de 1.5 a 2 minutos por slide, con tiempo sobrante para preguntas si las habrá.

## Design Ideas

**No crees slides aburridos.** Viñetas peladas sobre un fondo blanco no impresionarán a nadie. Considerá ideas de esta lista para cada slide.

### Antes de empezar

- **Elegí una paleta audaz e informada por el contenido**: la paleta debería sentirse diseñada para ESTE tema. Si cambiar tus colores por los de una presentación completamente distinta igual "funcionaría", no tomaste decisiones lo bastante específicas.
- **Dominancia sobre igualdad**: un color debería dominar (60-70% de peso visual), con 1-2 tonos de apoyo y un acento filoso. Nunca le des a todos los colores el mismo peso.
- **Contraste oscuro/claro**: fondos oscuros para slides de título + conclusión, claros para contenido (estructura "sándwich"). O apostá a oscuro en todo para una sensación premium.
- **Comprometete con un motivo visual**: elegí UN elemento distintivo y repetilo — marcos redondeados para imágenes, íconos en círculos coloreados. Llevalo a través de cada slide. **No uses una barra de color o franja de acento como motivo** (ver lista de Evitar).

### Paletas de color

Elegí colores que coincidan con tu tema — no caigas en el azul genérico. Usá estas paletas como inspiración:

| Tema | Primario | Secundario | Acento |
|-------|---------|-----------|--------|
| **Midnight Executive** | `1E2761` (navy) | `CADCFC` (ice blue) | `FFFFFF` (white) |
| **Forest & Moss** | `2C5F2D` (forest) | `97BC62` (moss) | `F5F5F5` (cream) |
| **Coral Energy** | `F96167` (coral) | `F9E795` (gold) | `2F3C7E` (navy) |
| **Warm Terracotta** | `B85042` (terracotta) | `E7E8D1` (sand) | `A7BEAE` (sage) |
| **Ocean Gradient** | `065A82` (deep blue) | `1C7293` (teal) | `21295C` (midnight) |
| **Charcoal Minimal** | `36454F` (charcoal) | `F2F2F2` (off-white) | `212121` (black) |
| **Teal Trust** | `028090` (teal) | `00A896` (seafoam) | `02C39A` (mint) |
| **Berry & Cream** | `6D2E46` (berry) | `A26769` (dusty rose) | `ECE2D0` (cream) |
| **Sage Calm** | `84B59F` (sage) | `69A297` (eucalyptus) | `50808E` (slate) |
| **Cherry Bold** | `990011` (cherry) | `FCF6F5` (off-white) | `2F3C7E` (navy) |

### Para cada slide

**Cada slide necesita un elemento visual** — imagen, gráfico, ícono o forma. Los slides solo-texto son olvidables.

**Opciones de layout:**
- Dos columnas (texto a la izquierda, ilustración a la derecha)
- Filas de ícono + texto (ícono en círculo coloreado, encabezado en negrita, descripción abajo)
- Grilla 2x2 o 2x3 (imagen en un lado, grilla de bloques de contenido en el otro)
- Imagen half-bleed (mitad izquierda o derecha completa) con superposición de contenido

**Display de datos:**
- Callouts de estadísticas grandes (números grandes 60-72pt con etiquetas chicas abajo)
- Columnas de comparación (antes/después, pros/contras, opciones lado a lado)
- Timeline o flujo de proceso (pasos numerados, flechas)

**Pulido visual:**
- Íconos en círculos pequeños coloreados junto a encabezados de sección
- Texto de acento en itálica para estadísticas clave o taglines

### Tipografía

**Los nombres de fuentes que escribís en el .pptx los renderiza el PowerPoint del usuario, no este entorno.** Tu QA visual renderiza vía LibreOffice, que sustituye fuentes que no tiene — y para algunas fuentes el sustituto tiene anchos diferentes, así que tu preview de QA puede mostrar overflow (o fit) de texto que el deck real no tendrá. Para mantener tu QA confiable:

- **Fuentes seguras** (renderizan true-to-width en QA *y* vienen con Office): **Arial, Calibri, Cambria, Times New Roman, Courier New, Bookman Old Style, Century Schoolbook**. Usalas para texto de cuerpo y cualquier cosa donde el fit importe.
- **Encabezados con personalidad a riesgo cero en QA**: emparejá un encabezado serif de la lista segura (Cambria, Bookman Old Style, Century Schoolbook) con un cuerpo sans de la lista segura (Calibri o Arial). Obtenés contraste visual sin renunciar a chequeos confiables de overflow.
- **Si el usuario pide una fuente fuera de la lista segura** (por ejemplo, Georgia o Trebuchet MS): usala donde el usuario pidió, pero dimensioná esos contenedores con holgura extra (~10%) y no confíes en el text-fit de QA en esos elementos — el preview de esa fuente es aproximado. Si el usuario no especificó, preferí fuentes de la lista segura para el texto de cuerpo.
- **Fuentes QA-poco-confiables** (el sustituto tiene anchos distintos — los chequeos de overflow pueden estar mal): Georgia, Trebuchet MS, Impact, Arial Black, Garamond, Consolas, Palatino Linotype. La sustitución de Calibri Light varía según el entorno; tratala como QA-poco-confiable. Está bien para títulos/acentos con holgura; no confíes en el text-fit de QA en estas.
- **Nunca caigas en Aptos por defecto** — el default post-2023 de Office no tiene sustituto métricamente compatible acá *y* falta en instalaciones viejas de Office, así que es poco confiable en ambos extremos.

| Elemento | Tamaño |
|---------|------|
| Título de slide | 36-44pt negrita |
| Encabezado de sección | 20-24pt negrita |
| Texto de cuerpo | 14-16pt |
| Leyendas | 10-12pt atenuadas |

### Espaciado

- Márgenes mínimos de 0.5"
- 0.3-0.5" entre bloques de contenido
- Dejá aire — no llenes cada pulgada

### Evitar (errores comunes)

- **No repitas el mismo layout** — variá columnas, tarjetas y callouts a través de los slides
- **No termines un título de slide con punto**
- **No dejes que los títulos se desplacen entre slides del mismo tipo** — los slides de contenido con el título arriba lo ponen en la misma posición, fuente, tamaño y alineación en cada slide; un tipo de slide diferente (un divisor de sección con el título al medio) puede ponerlo en otro lado
- **No cambies cómo se ven las etiquetas de gráficos de gráfico a gráfico** — las etiquetas de eje y datos usan el mismo color, fuente y tamaño en cada gráfico del deck; variá una solo donde un gráfico lo necesite (un segundo eje, una serie resaltada, una etiqueta sobre una barra oscura)
- **No centres el texto de cuerpo** — alineá a la izquierda párrafos y listas; centrá solo títulos
- **No escatimes en contraste de tamaño** — los títulos necesitan 36pt+ para destacarse del cuerpo de 14-16pt
- **No caigas en el azul por defecto** — elegí colores que reflejen el tema específico
- **No mezcles espaciados al azar** — elegí gaps de 0.3" o 0.5" y usalos consistentemente
- **No estiles un slide y dejes el resto pelados** — comprometete del todo o mantenelo simple en todo el deck
- **No crees slides solo-texto** — agregá imágenes, íconos, gráficos o elementos visuales; evitá título + viñetas pelados
- **No te olvides del padding del cuadro de texto** — al alinear líneas o formas con bordes de texto, configurá `margin: 0` en el cuadro de texto o compensá la forma por el padding
- **No uses elementos de bajo contraste** — íconos Y texto necesitan contraste fuerte contra el fondo; evitá texto claro sobre fondos claros o texto oscuro sobre fondos oscuros
- **NUNCA uses líneas de acento debajo de títulos** — estas son la marca de los slides generados por IA; usá espacio en blanco o color de fondo en su lugar
- **NUNCA agregues barras de color decorativas o franjas de acento** — esto incluye: barras de encabezado/pie que abarquen el ancho del slide, franjas verticales de barra lateral por un borde del slide, franjas finas de acento a lo largo de un borde de una tarjeta o bloque de contenido, y "bordes de un solo lado" en rectángulos. Estos se leen como relleno generado por IA. Si querés destacar una tarjeta, usá un tinte sutil de fondo, una sombra paralela o un ícono — no una franja de borde.
- **No caigas en fondos crema/beige por defecto** — cuando no se especifica fondo, usá blanco (`FFFFFF`) o la paleta de marca del usuario; evitá defaults neutros cálidos como `F5F5DC`, `FAF0E6`, `FAEBD7`, `FFF8E1`
- **No entregues texto que desborda su forma** — si el texto no cabe, reducí tamaño de fuente, partí en varios slides o agrandá el contenedor; nunca dejes contenido cortado o derramando más allá de los límites. **No achiques por debajo de los tamaños en la tabla de Tipografía** (texto de cuerpo 14pt, leyendas 10pt) en un deck que creás — una vez que llegás a ese piso, cortá palabras, agrandá el contenedor o partí el slide; al editar un deck o plantilla existente, igualá sus tamaños.

## QA (requerido)

Tu primer render usualmente tiene algunos problemas reales — solapamientos, overflow, desalineación. Encontralos y corregilos, re-renderizá solo los slides que cambiaste, y pará.

### QA de contenido (requerido)

Tool `script` (skill `pptx`, script `slide_text.py`), args `<ruta abs output.pptx>`.

Chequeá contenido faltante, typos, orden incorrecto.

**Al usar plantillas, chequeá texto de placeholder olvidado en la salida:**

Patrones a buscar (sin distinguir mayúsculas): `xxx` (tres o más), `lorem`, `ipsum`, `TODO`, `[insert`, `this … page layout` / `this … slide layout`.

Si aparecen, corregilos antes de declarar éxito.

### QA de archivo (requerido)

Tool `script` (skill `pptx`, script `office/validate.py`):

- Deck construido desde cero: args `<ruta abs output.pptx>`.
- Deck construido desde una plantilla: args `<ruta abs output.pptx> --original <ruta abs src.pptx>`.

**Si el deck vino de una plantilla, siempre pasá `--original`.** Una plantilla puede contener partes que el XSD rechaza, así que una ejecución pelada puede reportar fallos que nunca causaste — y una regresión genuina puede esconderse entre ellos. `--original` baselínea los chequeos de esquema y de slide contra la plantilla, suprimiendo errores que ya tenía. Los chequeos estructurales — relaciones, content types, gráficos — ignoran `--original` y reportan problemas heredados de la plantilla igual, así que leelos por sus propios méritos.

pptxgenjs emite XML de gráficos que PowerPoint se niega a abrir, y toda otra herramienta acepta: python-pptx abre esos decks, LibreOffice los renderiza, el XSD los pasa. Cada fallo nombra su corrección. Corregila en el generador y reconstruí.

**Un pass no es prueba de un archivo válido:** `validate.py` no atrapa todo lo que PowerPoint repara (un elemento de gráfico repetido más allá de su límite pasa); cuando eliminás una forma animada de un slide de plantilla, eliminá también el elemento `<p:timing>` del slide (sus animaciones se van con él), o PowerPoint ofrece reparar el deck.

### QA visual (requerido)

Convertí los slides a imágenes (ver [Convertir a imágenes](#convertir-a-imágenes)) e inspeccioná cada uno. Después de mirar fijo el código que genera, tendés a ver lo que esperás en lugar de lo que se renderizó, así que mirá las imágenes frescas (un subagente funciona bien para esto si tenés uno). Defectos visibles al usuario a buscar:

- **Overflow de texto o texto cortado en el borde de un cuadro o slide — chequeá esto primero.** Es el defecto más común y siempre visible al usuario. (Para una fuente que el previewer renderiza poco confiablemente según Tipografía, el preview es aproximado: confiá en la holgura de ~10% que dejaste, no en su fit aparente.)
- Elementos solapados (texto a través de formas, líneas a través de palabras, elementos apilados)
- Citas de fuentes o pies chocando con contenido arriba
- Elementos demasiado cerca (gaps < 0.3") o tarjetas/secciones casi tocándose
- Gaps desparejos (área vacía grande en un lugar, apretado en otro)
- Margen insuficiente de los bordes del slide (< 0.5")
- Columnas o elementos similares no alineados consistentemente
- Texto de bajo contraste (por ejemplo, texto gris claro sobre fondo crema)
- Decoración de plantilla mal posicionada después del reemplazo de texto — por ejemplo, un subrayado de título posicionado para una línea, pero el título reemplazado se partió en dos
- Íconos de bajo contraste (por ejemplo, íconos oscuros sobre fondos oscuros sin un círculo contrastante)
- Cuadros de texto demasiado angostos causando wrapping excesivo
- Títulos a distintas alturas, o etiquetas de gráficos que se ven distintas de gráfico a gráfico, a través de slides del mismo tipo — compará slides entre sí, no solo cada slide consigo mismo
- Una palabra o número partido en dos líneas — una palabra cortada a mitad, o una cifra separada de su unidad ("26" en una línea, "M" en la siguiente)
- Contenido de placeholder olvidado

## Convertir a imágenes

Convertí presentaciones a imágenes individuales de slide para inspección visual:

1. Tool `script` (skill `pptx`, script `office/soffice.py`), args `--headless --convert-to pdf <ruta abs output.pptx>`: el PDF queda junto al `.pptx`. Si LibreOffice no está instalado el script falla con un error claro: avisá que hace falta LibreOffice para el QA visual y ofrecé revisar el contenido con `slide_text.py` y `office/validate.py` mientras tanto.
2. Tool `script` (skill `pptx`, script `office/pdf2jpg.py`), args `<ruta abs output.pdf> <ruta abs carpeta de salida> --dpi 150` — escribe un JPG por página (`page-1.jpg`…, numerados al ancho del total de páginas) e imprime la ruta de cada uno.

**Pasá las rutas absolutas impresas directamente a la tool de vista.** Los archivos se numeran con ceros según el conteo de páginas: `slide-1.jpg` para decks de menos de 10 páginas, `slide-01.jpg` para 10-99, `slide-001.jpg` para 100+. Si usás un nombre de carpeta nuevo por corrida no arrastrás imágenes viejas; si reusás la carpeta, borrá los `slide-*.jpg` anteriores antes.

**Después de correcciones, repetí los dos pasos de arriba** — el PDF debe regenerarse desde el `.pptx` editado antes de renderizar de nuevo, o las imágenes no reflejarán tus cambios.

## Dependencias

Las bibliotecas ya están instaladas en el entorno: no ejecutes `pip install` ni `npm install` para usarlas. Sólo si la importación o el require fallan, instalá lo que falte con la tool `shell`.

- npm: `pptxgenjs` · `sharp` · `react` · `react-dom` · `react-icons` (se requieren desde `<SYNAPSE_PROJECT_ROOT>/backend/node_modules`)
- Python: `python-pptx`, `Pillow`, `defusedxml`, `lxml` (slide_text, thumbnail, clean, validate, add_slide, unpack, pack) · `pypdfium2` (renderizar PDF a JPG en `thumbnail.py` y `office/pdf2jpg.py`)
- Binario externo: LibreOffice (`soffice`), sólo para QA visual / conversión a PDF; `soffice.py` lo busca en el PATH y en las rutas de instalación por defecto de Windows. Si no está, crear con pptxgenjs, leer, validar y editar el paquete funcionan igual.
