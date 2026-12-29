<!-- Modified by SYNAPSE AI SAS from Anthropic's pdf skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder. -->
**CRÍTICO: DEBÉS completar estos pasos en orden. No saltees directo a escribir código.**

Si necesitás rellenar un formulario PDF, primero verificá si el PDF tiene campos de formulario rellenables. Ejecutá este script desde el directorio de este archivo:
`python scripts/check_fillable_fields.py <file.pdf>`, y según el resultado ve a "Campos rellenables" o "Campos no rellenables" y seguí esas instrucciones.

# Campos rellenables
Si el PDF tiene campos de formulario rellenables:
- Ejecutá este script desde el directorio de este archivo: `python scripts/extract_form_field_info.py <input.pdf> <field_info.json>`. Creará un archivo JSON con una lista de campos en este formato:
```
[
  {
    "field_id": (ID único del campo),
    "page": (número de página, base 1),
    "rect": ([left, bottom, right, top] cuadro delimitador en coordenadas PDF, y=0 es el fondo de la página),
    "type": ("text", "checkbox", "radio_group", or "choice"),
  },
  // Los checkboxes tienen propiedades "checked_value" y "unchecked_value":
  {
    "field_id": (ID único del campo),
    "page": (número de página, base 1),
    "type": "checkbox",
    "checked_value": (Configurá el campo a este valor para marcar el checkbox),
    "unchecked_value": (Configurá el campo a este valor para desmarcar el checkbox),
  },
  // Los radio groups tienen una lista "radio_options" con las opciones posibles.
  {
    "field_id": (ID único del campo),
    "page": (número de página, base 1),
    "type": "radio_group",
    "radio_options": [
      {
        "value": (configurá el campo a este valor para seleccionar esta opción de radio),
        "rect": (cuadro delimitador para el botón de radio de esta opción)
      },
      // Otras opciones de radio
    ]
  },
  // Los campos de opción múltiple tienen una lista "choice_options" con las opciones posibles:
  {
    "field_id": (ID único del campo),
    "page": (número de página, base 1),
    "type": "choice",
    "choice_options": [
      {
        "value": (configurá el campo a este valor para seleccionar esta opción),
        "text": (texto de visualización de la opción)
      },
      // Otras opciones de choice
    ],
  }
]
```
- Convertí el PDF a PNGs (una imagen por cada página) con este script (ejecutalo desde el directorio de este archivo):
`python scripts/convert_pdf_to_images.py <file.pdf> <output_directory>`
Luego analizá las imágenes para determinar el propósito de cada campo del formulario (asegurate de convertir las coordenadas del cuadro delimitador de PDF a coordenadas de imagen).
- Creá un archivo `field_values.json` en este formato con los valores a ingresar en cada campo:
```
[
  {
    "field_id": "last_name", // Debe coincidir con el field_id de `extract_form_field_info.py`
    "description": "The user's last name",
    "page": 1, // Debe coincidir con el valor "page" en field_info.json
    "value": "Simpson"
  },
  {
    "field_id": "Checkbox12",
    "description": "Checkbox to be checked if the user is 18 or over",
    "page": 1,
    "value": "/On" // Si es un checkbox, usá su valor "checked_value" para marcarlo. Si es un grupo de botones de radio, usá uno de los valores "value" en "radio_options".
  },
  // más campos
]
```
- Ejecutá el script `fill_fillable_fields.py` desde el directorio de este archivo para crear un PDF rellenado:
`python scripts/fill_fillable_fields.py <input pdf> <field_values.json> <output pdf>`
Este script verificará que los IDs de campo y los valores que proporcionaste sean válidos; si imprime mensajes de error, corregí los campos correspondientes e intentá de nuevo.

# Campos no rellenables
Si el PDF no tiene campos de formulario rellenables, agregarás anotaciones de texto. Primero intentá extraer coordenadas de la estructura del PDF (más preciso), luego recurrí a la estimación visual si es necesario.

## Paso 1: Intentá primero la extracción de estructura

Ejecutá este script para extraer etiquetas de texto, líneas y checkboxes con sus coordenadas PDF exactas:
`python scripts/extract_form_structure.py <input.pdf> form_structure.json`

Esto crea un archivo JSON que contiene:
- **labels**: Cada elemento de texto con coordenadas exactas (x0, top, x1, bottom en puntos PDF)
- **lines**: Líneas horizontales que definen los límites de las filas
- **checkboxes**: Pequeños rectángulos cuadrados que son checkboxes (con coordenadas del centro)
- **row_boundaries**: Posiciones superior/inferior de filas calculadas a partir de líneas horizontales

**Revisá los resultados**: Si `form_structure.json` tiene etiquetas significativas (elementos de texto que corresponden a campos del formulario), usá el **Enfoque A: Coordenadas basadas en estructura**. Si el PDF es escaneado/basado en imagen y tiene pocas o ninguna etiqueta, usá el **Enfoque B: Estimación visual**.

---

## Enfoque A: Coordenadas basadas en estructura (preferido)

Usá esto cuando `extract_form_structure.py` encontró etiquetas de texto en el PDF.

### A.1: Analizá la estructura

Leé form_structure.json e identificá:

1. **Grupos de etiquetas**: Elementos de texto adyacentes que forman una sola etiqueta (por ejemplo, "Last" + "Name")
2. **Estructura de filas**: Etiquetas con valores `top` similares están en la misma fila
3. **Columnas de campos**: Las áreas de entrada comienzan después del final de la etiqueta (x0 = label.x1 + gap)
4. **Checkboxes**: Usá las coordenadas del checkbox directamente desde la estructura

**Sistema de coordenadas**: Coordenadas PDF donde y=0 está en la PARTE SUPERIOR de la página, y aumenta hacia abajo.

### A.2: Verificá elementos faltantes

La extracción de estructura puede no detectar todos los elementos del formulario. Casos comunes:
- **Checkboxes circulares**: Solo los rectángulos cuadrados se detectan como checkboxes
- **Gráficos complejos**: Elementos decorativos o controles de formulario no estándar
- **Elementos desvanecidos o de colores claros**: Pueden no extraerse

Si ves campos de formulario en las imágenes del PDF que no están en form_structure.json, necesitarás usar **análisis visual** para esos campos específicos (ver "Enfoque híbrido" abajo).

### A.3: Creá fields.json con coordenadas PDF

Para cada campo, calculá las coordenadas de entrada a partir de la estructura extraída:

**Campos de texto:**
- entry x0 = label x1 + 5 (pequeño espacio después de la etiqueta)
- entry x1 = x0 de la siguiente etiqueta, o límite de fila
- entry top = igual que label top
- entry bottom = línea de límite de fila debajo, o label bottom + row_height

**Checkboxes:**
- Usá las coordenadas del rectángulo del checkbox directamente desde form_structure.json
- entry_bounding_box = [checkbox.x0, checkbox.top, checkbox.x1, checkbox.bottom]

Creá fields.json usando `pdf_width` y `pdf_height` (señala coordenadas PDF):
```json
{
  "pages": [
    {"page_number": 1, "pdf_width": 612, "pdf_height": 792}
  ],
  "form_fields": [
    {
      "page_number": 1,
      "description": "Last name entry field",
      "field_label": "Last Name",
      "label_bounding_box": [43, 63, 87, 73],
      "entry_bounding_box": [92, 63, 260, 79],
      "entry_text": {"text": "Smith", "font_size": 10}
    },
    {
      "page_number": 1,
      "description": "US Citizen Yes checkbox",
      "field_label": "Yes",
      "label_bounding_box": [260, 200, 280, 210],
      "entry_bounding_box": [285, 197, 292, 205],
      "entry_text": {"text": "X"}
    }
  ]
}
```

**Importante**: Usá `pdf_width`/`pdf_height` y coordenadas directamente desde form_structure.json.

### A.4: Validá los cuadros delimitadores

Antes de rellenar, verificá tus cuadros delimitadores en busca de errores:
`python scripts/check_bounding_boxes.py fields.json`

Esto verifica cuadros delimitadores que se intersectan y cuadros de entrada demasiado pequeños para el tamaño de fuente. Corregí cualquier error reportado antes de rellenar.

---

## Enfoque B: Estimación visual (fallback)

Usá esto cuando el PDF es escaneado/basado en imagen y la extracción de estructura no encontró etiquetas de texto usables (por ejemplo, todo el texto aparece como patrones "(cid:X)").

### B.1: Convertí el PDF a imágenes

`python scripts/convert_pdf_to_images.py <input.pdf> <images_dir/>`

### B.2: Identificación inicial de campos

Examiná cada imagen de página para identificar secciones del formulario y obtener **estimaciones aproximadas** de las ubicaciones de los campos:
- Etiquetas de campos del formulario y sus posiciones aproximadas
- Áreas de entrada (líneas, cajas o espacios en blanco para texto)
- Checkboxes y sus ubicaciones aproximadas

Para cada campo, anotá coordenadas de píxel aproximadas (no necesitan ser precisas todavía).

### B.3: Refinamiento con zoom (CRÍTICO para precisión)

Para cada campo, recortá una región alrededor de la posición estimada para refinar las coordenadas con precisión.

**Creá un recorte con zoom usando ImageMagick:**
```bash
magick <page_image> -crop <width>x<height>+<x>+<y> +repage <crop_output.png>
```

Donde:
- `<x>, <y>` = esquina superior izquierda de la región de recorte (usá tu estimación aproximada menos padding)
- `<width>, <height>` = tamaño de la región de recorte (área del campo más ~50px de padding a cada lado)

**Ejemplo:** Para refinar un campo "Name" estimado alrededor de (100, 150):
```bash
magick images_dir/page_1.png -crop 300x80+50+120 +repage crops/name_field.png
```

(Nota: si el comando `magick` no está disponible, probá `convert` con los mismos argumentos).

**Examiná la imagen recortada** para determinar coordenadas precisas:
1. Identificá el píxel exacto donde comienza el área de entrada (después de la etiqueta)
2. Identificá dónde termina el área de entrada (antes del siguiente campo o borde)
3. Identificá el top y bottom de la línea/caja de entrada

**Convertí las coordenadas del recorte de vuelta a coordenadas de la imagen completa:**
- full_x = crop_x + crop_offset_x
- full_y = crop_y + crop_offset_y

Ejemplo: Si el recorte comenzó en (50, 120) y la caja de entrada comienza en (52, 18) dentro del recorte:
- entry_x0 = 52 + 50 = 102
- entry_top = 18 + 120 = 138

**Repetí para cada campo**, agrupando campos cercanos en recortes únicos cuando sea posible.

### B.4: Creá fields.json con coordenadas refinadas

Creá fields.json usando `image_width` y `image_height` (señala coordenadas de imagen):
```json
{
  "pages": [
    {"page_number": 1, "image_width": 1700, "image_height": 2200}
  ],
  "form_fields": [
    {
      "page_number": 1,
      "description": "Last name entry field",
      "field_label": "Last Name",
      "label_bounding_box": [120, 175, 242, 198],
      "entry_bounding_box": [255, 175, 720, 218],
      "entry_text": {"text": "Smith", "font_size": 10}
    }
  ]
}
```

**Importante**: Usá `image_width`/`image_height` y las coordenadas de píxel refinadas del análisis de zoom.

### B.5: Validá los cuadros delimitadores

Antes de rellenar, verificá tus cuadros delimitadores en busca de errores:
`python scripts/check_bounding_boxes.py fields.json`

Esto verifica cuadros delimitadores que se intersectan y cuadros de entrada demasiado pequeños para el tamaño de fuente. Corregí cualquier error reportado antes de rellenar.

---

## Enfoque híbrido: Estructura + Visual

Usá esto cuando la extracción de estructura funciona para la mayoría de los campos pero omite algunos elementos (por ejemplo, checkboxes circulares, controles de formulario inusuales).

1. **Usá el Enfoque A** para campos que fueron detectados en form_structure.json
2. **Convertí el PDF a imágenes** para análisis visual de los campos faltantes
3. **Usá refinamiento con zoom** (del Enfoque B) para los campos faltantes
4. **Combiná coordenadas**: Para campos de la extracción de estructura, usá `pdf_width`/`pdf_height`. Para campos estimados visualmente, debés convertir coordenadas de imagen a coordenadas PDF:
   - pdf_x = image_x * (pdf_width / image_width)
   - pdf_y = image_y * (pdf_height / image_height)
5. **Usá un único sistema de coordenadas** en fields.json — convertí todo a coordenadas PDF con `pdf_width`/`pdf_height`

---

## Paso 2: Validá antes de rellenar

**Siempre validá los cuadros delimitadores antes de rellenar:**
`python scripts/check_bounding_boxes.py fields.json`

Esto verifica:
- Cuadros delimitadores que se intersectan (causarían texto superpuesto)
- Cuadros de entrada demasiado pequeños para el tamaño de fuente especificado

Corregí cualquier error reportado en fields.json antes de proceder.

## Paso 3: Rellená el formulario

El script de relleno detecta automáticamente el sistema de coordenadas y maneja la conversión:
`python scripts/fill_pdf_form_with_annotations.py <input.pdf> fields.json <output.pdf>`

## Paso 4: Verificá la salida

Convertí el PDF rellenado a imágenes y verificá la ubicación del texto:
`python scripts/convert_pdf_to_images.py <output.pdf> <verify_images/>`

Si el texto está mal posicionado:
- **Enfoque A**: Verificá que estés usando coordenadas PDF de form_structure.json con `pdf_width`/`pdf_height`
- **Enfoque B**: Verificá que las dimensiones de la imagen coincidan y las coordenadas sean píxeles precisos
- **Híbrido**: Asegurate de que las conversiones de coordenadas sean correctas para los campos estimados visualmente