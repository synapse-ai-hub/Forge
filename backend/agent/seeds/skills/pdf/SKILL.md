---
name: pdf
description: "Leer y manipular archivos PDF: extraer texto y tablas, fusionar, dividir, rotar páginas, agregar marcas de agua, cifrar y descifrar, extraer imágenes, hacer OCR de PDFs escaneados, crear PDFs nuevos y rellenar formularios PDF."
triggers: archivo .pdf, leer o extraer texto o tablas de un PDF, fusionar o combinar PDFs, dividir un PDF, rotar páginas, agregar marca de agua, crear un PDF, rellenar un formulario PDF, cifrar o descifrar un PDF, extraer imágenes de un PDF, OCR de un PDF escaneado
license: Complete terms in LICENSE.txt
metadata:
  adapted-from: "Anthropic pdf skill (github.com/anthropics/skills), Apache-2.0"
  modified-by: "SYNAPSE AI SAS for synapseForge - see NOTICE in this folder"
---

# Guía de procesamiento de PDF


## Panorama general

Esta guía cubre las operaciones esenciales de procesamiento de PDF usando bibliotecas de Python. Para funcionalidades avanzadas, bibliotecas de JavaScript y ejemplos detallados, leé `references/guia_avanzada.md`. Si necesitás rellenar un formulario PDF, leé `references/formularios.md` y seguí sus instrucciones.

> Ejecutá los scripts de esta skill con la tool `script`, pasando la ruta relativa dentro de `scripts/` (ej. `extract_form_field_info.py`) y los argumentos en `args`. Los archivos que reciben como argumento van siempre con su **ruta absoluta real**: la del archivo con el que estás trabajando (nunca un nombre relativo ni una ruta de ejemplo).
>
> La tool `script` sólo ejecuta archivos de `scripts/` de esta skill, y su directorio de trabajo es esa misma carpeta `scripts/`: una ruta relativa de salida terminaría ahí. Por eso **todas las rutas de salida van absolutas** y apuntan al directorio del archivo con el que trabajás.
>
> Las guías de `references/` se leen con la tool `reference`, pasando `skill="pdf"` y `file="references/<archivo>.md"`.
>
> Lo que no es un script de la skill va con la tool `shell`: tu propio `.py` (pypdf, pdfplumber, reportlab o pypdfium2) escrito en el workspace y ejecutado con `python archivo.py`, y todo lo de JavaScript (`pdf-lib`, `pdfjs-dist`) con `node`.
>
> En todos los ejemplos de abajo los nombres de archivo son de mentira: reemplazalos siempre por la ruta absoluta real.

## Scripts

| Script | Args | Qué hace |
|---|---|---|
| `check_fillable_fields.py` | `<in.pdf>` | Dice si el PDF tiene campos de formulario rellenables |
| `extract_form_field_info.py` | `<in.pdf> <out.json>` | Extrae los campos rellenables: id, tipo, página y rectángulo |
| `fill_fillable_fields.py` | `<in.pdf> <field_values.json> <out.pdf>` | Rellena un formulario con campos rellenables |
| `extract_form_structure.py` | `<in.pdf> <out.json>` | Estructura de un formulario sin campos: etiquetas, líneas, checkboxes y filas |
| `fill_pdf_form_with_annotations.py` | `<in.pdf> <fields.json> <out.pdf>` | Rellena un formulario sin campos, con anotaciones de texto |
| `check_bounding_boxes.py` | `<fields.json>` | Valida que las cajas de etiqueta y de entrada no se solapen |
| `create_validation_image.py` | `<página> <fields.json> <img_in> <img_out>` | Dibuja las cajas sobre la página para verificar a ojo |
| `convert_pdf_to_images.py` | `<in.pdf> <carpeta de salida>` | Un PNG por página (`page_1.png`…) |

## Inicio rápido

```python
from pypdf import PdfReader, PdfWriter

# Leer un PDF
reader = PdfReader("document.pdf")
print(f"Pages: {len(reader.pages)}")

# Extraer texto
text = ""
for page in reader.pages:
    text += page.extract_text()
```

## Bibliotecas de Python

### pypdf - Operaciones básicas

#### Fusionar PDFs
```python
from pypdf import PdfWriter, PdfReader

writer = PdfWriter()
for pdf_file in ["doc1.pdf", "doc2.pdf", "doc3.pdf"]:
    reader = PdfReader(pdf_file)
    for page in reader.pages:
        writer.add_page(page)

with open("merged.pdf", "wb") as output:
    writer.write(output)
```

#### Dividir PDF
```python
reader = PdfReader("input.pdf")
for i, page in enumerate(reader.pages):
    writer = PdfWriter()
    writer.add_page(page)
    with open(f"page_{i+1}.pdf", "wb") as output:
        writer.write(output)
```

#### Extraer metadatos
```python
reader = PdfReader("document.pdf")
meta = reader.metadata
print(f"Title: {meta.title}")
print(f"Author: {meta.author}")
print(f"Subject: {meta.subject}")
print(f"Creator: {meta.creator}")
```

#### Rotar páginas
```python
reader = PdfReader("input.pdf")
writer = PdfWriter()

page = reader.pages[0]
page.rotate(90)  # Rotar 90 grados en sentido horario
writer.add_page(page)

with open("rotated.pdf", "wb") as output:
    writer.write(output)
```

### pdfplumber - Extracción de texto y tablas

#### Extraer texto con layout
```python
import pdfplumber

with pdfplumber.open("document.pdf") as pdf:
    for page in pdf.pages:
        text = page.extract_text()
        print(text)
```

#### Extraer tablas
```python
with pdfplumber.open("document.pdf") as pdf:
    for i, page in enumerate(pdf.pages):
        tables = page.extract_tables()
        for j, table in enumerate(tables):
            print(f"Table {j+1} on page {i+1}:")
            for row in table:
                print(row)
```

#### Extracción avanzada de tablas
```python
import pandas as pd

with pdfplumber.open("document.pdf") as pdf:
    all_tables = []
    for page in pdf.pages:
        tables = page.extract_tables()
        for table in tables:
            if table:  # Verificar que la tabla no esté vacía
                df = pd.DataFrame(table[1:], columns=table[0])
                all_tables.append(df)

# Combinar todas las tablas
if all_tables:
    combined_df = pd.concat(all_tables, ignore_index=True)
    combined_df.to_excel("extracted_tables.xlsx", index=False)
```

### reportlab - Crear PDFs

#### Creación básica de PDF
```python
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

c = canvas.Canvas("hello.pdf", pagesize=letter)
width, height = letter

# Agregar texto
c.drawString(100, height - 100, "Hello World!")
c.drawString(100, height - 120, "This is a PDF created with reportlab")

# Agregar una línea
c.line(100, height - 140, 400, height - 140)

# Guardar
c.save()
```

#### Crear PDF con múltiples páginas
```python
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet

doc = SimpleDocTemplate("report.pdf", pagesize=letter)
styles = getSampleStyleSheet()
story = []

# Agregar contenido
title = Paragraph("Report Title", styles['Title'])
story.append(title)
story.append(Spacer(1, 12))

body = Paragraph("This is the body of the report. " * 20, styles['Normal'])
story.append(body)
story.append(PageBreak())

# Página 2
story.append(Paragraph("Page 2", styles['Heading1']))
story.append(Paragraph("Content for page 2", styles['Normal']))

# Construir PDF
doc.build(story)
```

#### Subíndices y superíndices

**IMPORTANTE**: Nunca uses caracteres Unicode de subíndice/superíndice (₀₁₂₃₄₅₆₇₈₉, ⁰¹²³⁴⁵⁶⁷⁸⁹) en PDFs de ReportLab. Las fuentes integradas no incluyen estos glifos, por lo que se renderizan como cuadrados negros sólidos.

En su lugar, usá las etiquetas de marcado XML de ReportLab en objetos Paragraph:
```python
from reportlab.platypus import Paragraph
from reportlab.lib.styles import getSampleStyleSheet

styles = getSampleStyleSheet()

# Subíndices: usá la etiqueta <sub>
chemical = Paragraph("H<sub>2</sub>O", styles['Normal'])

# Superíndices: usá la etiqueta <super>
squared = Paragraph("x<super>2</super> + y<super>2</super>", styles['Normal'])
```

Para texto dibujado en canvas (no objetos Paragraph), ajustá manualmente el tamaño y la posición de la fuente en lugar de usar subíndices/superíndices Unicode.

## Tareas comunes

### Extraer texto de PDFs escaneados
```python
# Requiere el binario de Tesseract instalado en el sistema
import pypdfium2 as pdfium
import pytesseract

pdf = pdfium.PdfDocument("<ruta absoluta de scanned.pdf>")

text = ""
for n in range(len(pdf)):
    page = pdf[n]
    image = page.render(scale=200 / 72).to_pil()
    page.close()
    text += f"Page {n + 1}:\n"
    text += pytesseract.image_to_string(image)
    text += "\n\n"
pdf.close()

print(text)
```

Si Tesseract no está instalado, `pytesseract` falla: avisá que el OCR necesita ese binario y ofrecé como alternativa extraer el texto embebido (si lo hay) o convertir las páginas a imágenes para leerlas a ojo.

### Agregar marca de agua
```python
from pypdf import PdfReader, PdfWriter

# Crear marca de agua (o cargar una existente)
watermark = PdfReader("watermark.pdf").pages[0]

# Aplicar a todas las páginas
reader = PdfReader("document.pdf")
writer = PdfWriter()

for page in reader.pages:
    page.merge_page(watermark)
    writer.add_page(page)

with open("watermarked.pdf", "wb") as output:
    writer.write(output)
```

### Extraer imágenes
```python
from pypdf import PdfReader

reader = PdfReader("<ruta absoluta de input.pdf>")

for n, page in enumerate(reader.pages, 1):
    for i, img in enumerate(page.images, 1):
        img.image.save(f"<carpeta de salida>/p{n}_{i}.png")
```

### Protección con contraseña
```python
from pypdf import PdfReader, PdfWriter

reader = PdfReader("input.pdf")
writer = PdfWriter()

for page in reader.pages:
    writer.add_page(page)

# Agregar contraseña
writer.encrypt("userpassword", "ownerpassword")

with open("encrypted.pdf", "wb") as output:
    writer.write(output)
```

## Referencia rápida

| Tarea | Mejor herramienta | Comando/Código |
|------|-----------|--------------|
| Fusionar PDFs | pypdf | `writer.add_page(page)` |
| Dividir PDFs | pypdf | Una página por archivo |
| Extraer texto | pdfplumber | `page.extract_text()` |
| Extraer tablas | pdfplumber | `page.extract_tables()` |
| Crear PDFs | reportlab | Canvas o Platypus |
| OCR en PDFs escaneados | pytesseract | Convertir a imagen primero (`pypdfium2`) |
| Rellenar formularios PDF | pypdf o pdf-lib | Ver `references/formularios.md` |

## Próximos pasos

- Para uso avanzado de pypdfium2, leé `references/guia_avanzada.md` con la tool `reference`
- Para bibliotecas de JavaScript (pdf-lib, pdfjs-dist), leé `references/guia_avanzada.md` con la tool `reference` y ejecutá el `.js` con la tool `shell` (`node archivo.js`)
- Si necesitás rellenar un formulario PDF, seguí las instrucciones de `references/formularios.md` (tool `reference`)
- Para guías de troubleshooting, leé `references/guia_avanzada.md` con la tool `reference`

## Reference Guide

- `references/guia_avanzada.md` — Funcionalidades avanzadas: pypdfium2, pdf-lib, pdfjs-dist, técnicas avanzadas de Python (pdfplumber, reportlab), flujos complejos, optimización de rendimiento y troubleshooting.
- `references/formularios.md` — Guía completa para rellenar formularios PDF: formularios con campos rellenables y sin campos rellenables (con enfoque de estructura, estimación visual e híbrido).

## Dependencias

Las bibliotecas ya están instaladas en el entorno: no ejecutes `pip install` ni `npm install` para usarlas. Sólo si la importación falla, instalá lo que falte con la tool `shell`.

- Python: `pypdf` · `pdfplumber` · `reportlab` · `pypdfium2` · `Pillow` · `pandas` (sólo para exportar tablas a Excel) · `pytesseract` (OCR)
- npm: `pdf-lib` · `pdfjs-dist`
- Binario externo: **Tesseract**, necesario únicamente para OCR de PDFs escaneados. Si no está instalado, las demás operaciones funcionan igual.
