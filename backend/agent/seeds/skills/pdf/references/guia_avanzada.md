<!-- Modified by SYNAPSE AI SAS from Anthropic's pdf skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder. -->
# Referencia avanzada de procesamiento de PDF

Este documento contiene funcionalidades avanzadas de procesamiento de PDF, ejemplos detallados y bibliotecas adicionales que no están cubiertas en las instrucciones principales de la skill.

## Biblioteca pypdfium2 

### Panorama general
pypdfium2 es un binding de Python para PDFium (la biblioteca PDF de Chromium). Es excelente para renderizado rápido de PDF y generación de imágenes.

### Renderizar PDF a imágenes
```python
import pypdfium2 as pdfium
from PIL import Image

# Cargar PDF
pdf = pdfium.PdfDocument("document.pdf")

# Renderizar página a imagen
page = pdf[0]  # Primera página
bitmap = page.render(
    scale=2.0,  # Mayor resolución
    rotation=0  # Sin rotación
)

# Convertir a imagen PIL
img = bitmap.to_pil()
img.save("page_1.png", "PNG")

# Procesar múltiples páginas
for i, page in enumerate(pdf):
    bitmap = page.render(scale=1.5)
    img = bitmap.to_pil()
    img.save(f"page_{i+1}.jpg", "JPEG", quality=90)
```

### Extraer texto con pypdfium2
```python
import pypdfium2 as pdfium

pdf = pdfium.PdfDocument("document.pdf")
for i, page in enumerate(pdf):
    textpage = page.get_textpage()
    text = textpage.get_text_range()
    print(f"Page {i+1} text length: {len(text)} chars")
```

## Bibliotecas de JavaScript

### pdf-lib 

pdf-lib es una potente biblioteca de JavaScript para crear y modificar documentos PDF en cualquier entorno de JavaScript.

#### Cargar y manipular un PDF existente
```javascript
import { PDFDocument } from 'pdf-lib';
import fs from 'fs';

async function manipulatePDF() {
    // Cargar PDF existente
    const existingPdfBytes = fs.readFileSync('input.pdf');
    const pdfDoc = await PDFDocument.load(existingPdfBytes);

    // Obtener cantidad de páginas
    const pageCount = pdfDoc.getPageCount();
    console.log(`Document has ${pageCount} pages`);

    // Agregar nueva página
    const newPage = pdfDoc.addPage([600, 400]);
    newPage.drawText('Added by pdf-lib', {
        x: 100,
        y: 300,
        size: 16
    });

    // Guardar PDF modificado
    const pdfBytes = await pdfDoc.save();
    fs.writeFileSync('modified.pdf', pdfBytes);
}
```

#### Crear PDFs complejos desde cero
```javascript
import { PDFDocument, rgb, StandardFonts } from 'pdf-lib';
import fs from 'fs';

async function createPDF() {
    const pdfDoc = await PDFDocument.create();

    // Agregar fuentes
    const helveticaFont = await pdfDoc.embedFont(StandardFonts.Helvetica);
    const helveticaBold = await pdfDoc.embedFont(StandardFonts.HelveticaBold);

    // Agregar página
    const page = pdfDoc.addPage([595, 842]); // Tamaño A4
    const { width, height } = page.getSize();

    // Agregar texto con estilo
    page.drawText('Invoice #12345', {
        x: 50,
        y: height - 50,
        size: 18,
        font: helveticaBold,
        color: rgb(0.2, 0.2, 0.8)
    });

    // Agregar rectángulo (fondo del encabezado)
    page.drawRectangle({
        x: 40,
        y: height - 100,
        width: width - 80,
        height: 30,
        color: rgb(0.9, 0.9, 0.9)
    });

    // Agregar contenido tipo tabla
    const items = [
        ['Item', 'Qty', 'Price', 'Total'],
        ['Widget', '2', '$50', '$100'],
        ['Gadget', '1', '$75', '$75']
    ];

    let yPos = height - 150;
    items.forEach(row => {
        let xPos = 50;
        row.forEach(cell => {
            page.drawText(cell, {
                x: xPos,
                y: yPos,
                size: 12,
                font: helveticaFont
            });
            xPos += 120;
        });
        yPos -= 25;
    });

    const pdfBytes = await pdfDoc.save();
    fs.writeFileSync('created.pdf', pdfBytes);
}
```

#### Operaciones avanzadas de merge y split
```javascript
import { PDFDocument } from 'pdf-lib';
import fs from 'fs';

async function mergePDFs() {
    // Crear documento nuevo
    const mergedPdf = await PDFDocument.create();

    // Cargar PDFs fuente
    const pdf1Bytes = fs.readFileSync('doc1.pdf');
    const pdf2Bytes = fs.readFileSync('doc2.pdf');

    const pdf1 = await PDFDocument.load(pdf1Bytes);
    const pdf2 = await PDFDocument.load(pdf2Bytes);

    // Copiar páginas del primer PDF
    const pdf1Pages = await mergedPdf.copyPages(pdf1, pdf1.getPageIndices());
    pdf1Pages.forEach(page => mergedPdf.addPage(page));

    // Copiar páginas específicas del segundo PDF (páginas 0, 2, 4)
    const pdf2Pages = await mergedPdf.copyPages(pdf2, [0, 2, 4]);
    pdf2Pages.forEach(page => mergedPdf.addPage(page));

    const mergedPdfBytes = await mergedPdf.save();
    fs.writeFileSync('merged.pdf', mergedPdfBytes);
}
```

### pdfjs-dist 

PDF.js es la biblioteca de JavaScript de Mozilla para renderizar PDFs en el navegador.

#### Carga y renderizado básico de PDF
```javascript
import * as pdfjsLib from 'pdfjs-dist';

// Configurar worker (importante para rendimiento)
pdfjsLib.GlobalWorkerOptions.workerSrc = './pdf.worker.js';

async function renderPDF() {
    // Cargar PDF
    const loadingTask = pdfjsLib.getDocument('document.pdf');
    const pdf = await loadingTask.promise;

    console.log(`Loaded PDF with ${pdf.numPages} pages`);

    // Obtener primera página
    const page = await pdf.getPage(1);
    const viewport = page.getViewport({ scale: 1.5 });

    // Renderizar a canvas
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    canvas.height = viewport.height;
    canvas.width = viewport.width;

    const renderContext = {
        canvasContext: context,
        viewport: viewport
    };

    await page.render(renderContext).promise;
    document.body.appendChild(canvas);
}
```

#### Extraer texto con coordenadas
```javascript
import * as pdfjsLib from 'pdfjs-dist';

async function extractText() {
    const loadingTask = pdfjsLib.getDocument('document.pdf');
    const pdf = await loadingTask.promise;

    let fullText = '';

    // Extraer texto de todas las páginas
    for (let i = 1; i <= pdf.numPages; i++) {
        const page = await pdf.getPage(i);
        const textContent = await page.getTextContent();

        const pageText = textContent.items
            .map(item => item.str)
            .join(' ');

        fullText += `\n--- Page ${i} ---\n${pageText}`;

        // Obtener texto con coordenadas para procesamiento avanzado
        const textWithCoords = textContent.items.map(item => ({
            text: item.str,
            x: item.transform[4],
            y: item.transform[5],
            width: item.width,
            height: item.height
        }));
    }

    console.log(fullText);
    return fullText;
}
```

#### Extraer anotaciones y formularios
```javascript
import * as pdfjsLib from 'pdfjs-dist';

async function extractAnnotations() {
    const loadingTask = pdfjsLib.getDocument('annotated.pdf');
    const pdf = await loadingTask.promise;

    for (let i = 1; i <= pdf.numPages; i++) {
        const page = await pdf.getPage(i);
        const annotations = await page.getAnnotations();

        annotations.forEach(annotation => {
            console.log(`Annotation type: ${annotation.subtype}`);
            console.log(`Content: ${annotation.contents}`);
            console.log(`Coordinates: ${JSON.stringify(annotation.rect)}`);
        });
    }
}
```

## Operaciones avanzadas de línea de comandos

### Funcionalidades avanzadas de poppler-utils

#### Extraer texto con coordenadas de cuadros delimitadores
```bash
# Extraer texto con coordenadas de cuadros delimitadores (esencial para datos estructurados)
pdftotext -bbox-layout document.pdf output.xml

# La salida XML contiene coordenadas precisas para cada elemento de texto
```

#### Conversión avanzada de imágenes
```bash
# Convertir a imágenes PNG con resolución específica
pdftoppm -png -r 300 document.pdf output_prefix

# Convertir rango de páginas específico con alta resolución
pdftoppm -png -r 600 -f 1 -l 3 document.pdf high_res_pages

# Convertir a JPEG con configuración de calidad
pdftoppm -jpeg -jpegopt quality=85 -r 200 document.pdf jpeg_output
```

#### Extraer imágenes embebidas
```bash
# Extraer todas las imágenes embebidas con metadatos
pdfimages -j -p document.pdf page_images

# Listar info de imágenes sin extraer
pdfimages -list document.pdf

# Extraer imágenes en su formato original
pdfimages -all document.pdf images/img
```

### Funcionalidades avanzadas de qpdf

#### Manipulación compleja de páginas
```bash
# Dividir PDF en grupos de páginas
qpdf --split-pages=3 input.pdf output_group_%02d.pdf

# Extraer páginas específicas con rangos complejos
qpdf input.pdf --pages input.pdf 1,3-5,8,10-end -- extracted.pdf

# Fusionar páginas específicas de múltiples PDFs
qpdf --empty --pages doc1.pdf 1-3 doc2.pdf 5-7 doc3.pdf 2,4 -- combined.pdf
```

#### Optimización y reparación de PDF
```bash
# Optimizar PDF para web (linearizar para streaming)
qpdf --linearize input.pdf optimized.pdf

# Eliminar objetos no usados y comprimir
qpdf --optimize-level=all input.pdf compressed.pdf

# Intentar reparar estructura PDF corrupta
qpdf --check input.pdf
qpdf --fix-qdf damaged.pdf repaired.pdf

# Mostrar estructura PDF detallada para debugging
qpdf --show-all-pages input.pdf > structure.txt
```

#### Cifrado avanzado
```bash
# Agregar protección con contraseña con permisos específicos
qpdf --encrypt user_pass owner_pass 256 --print=none --modify=none -- input.pdf encrypted.pdf

# Verificar estado de cifrado
qpdf --show-encryption encrypted.pdf

# Eliminar protección con contraseña (requiere contraseña)
qpdf --password=secret123 --decrypt encrypted.pdf decrypted.pdf
```

## Técnicas avanzadas de Python

### Funcionalidades avanzadas de pdfplumber

#### Extraer texto con coordenadas precisas
```python
import pdfplumber

with pdfplumber.open("document.pdf") as pdf:
    page = pdf.pages[0]

    # Extraer todo el texto con coordenadas
    chars = page.chars
    for char in chars[:10]:  # Primeros 10 caracteres
        print(f"Char: '{char['text']}' at x:{char['x0']:.1f} y:{char['y0']:.1f}")

    # Extraer texto por cuadro delimitador (left, top, right, bottom)
    bbox_text = page.within_bbox((100, 100, 400, 200)).extract_text()
```

#### Extracción avanzada de tablas con configuración personalizada
```python
import pdfplumber
import pandas as pd

with pdfplumber.open("complex_table.pdf") as pdf:
    page = pdf.pages[0]

    # Extraer tablas con configuración personalizada para layouts complejos
    table_settings = {
        "vertical_strategy": "lines",
        "horizontal_strategy": "lines",
        "snap_tolerance": 3,
        "intersection_tolerance": 15
    }
    tables = page.extract_tables(table_settings)

    # Debugging visual para extracción de tablas
    img = page.to_image(resolution=150)
    img.save("debug_layout.png")
```

### Funcionalidades avanzadas de reportlab

#### Crear reportes profesionales con tablas
```python
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors

# Datos de muestra
data = [
    ['Product', 'Q1', 'Q2', 'Q3', 'Q4'],
    ['Widgets', '120', '135', '142', '158'],
    ['Gadgets', '85', '92', '98', '105']
]

# Crear PDF con tabla
doc = SimpleDocTemplate("report.pdf")
elements = []

# Agregar título
styles = getSampleStyleSheet()
title = Paragraph("Quarterly Sales Report", styles['Title'])
elements.append(title)

# Agregar tabla con estilo avanzado
table = Table(data)
table.setStyle(TableStyle([
    ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
    ('FONTSIZE', (0, 0), (-1, 0), 14),
    ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
    ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
    ('GRID', (0, 0), (-1, -1), 1, colors.black)
]))
elements.append(table)

doc.build(elements)
```

## Flujos de trabajo complejos

### Extraer figuras/imágenes de un PDF

#### Método 1: Usando pdfimages (el más rápido)
```bash
# Extraer todas las imágenes con calidad original
pdfimages -all document.pdf images/img
```

#### Método 2: Usando pypdfium2 + procesamiento de imágenes
```python
import pypdfium2 as pdfium
from PIL import Image
import numpy as np

def extract_figures(pdf_path, output_dir):
    pdf = pdfium.PdfDocument(pdf_path)

    for page_num, page in enumerate(pdf):
        # Renderizar página en alta resolución
        bitmap = page.render(scale=3.0)
        img = bitmap.to_pil()

        # Convertir a numpy para procesamiento
        img_array = np.array(img)

        # Detección simple de figuras (regiones no blancas)
        mask = np.any(img_array != [255, 255, 255], axis=2)

        # Encontrar contornos y extraer cuadros delimitadores
        # (Esto está simplificado - una implementación real necesitaría detección más sofisticada)

        # Guardar figuras detectadas
        # ... la implementación depende de necesidades específicas
```

### Procesamiento por lotes de PDFs con manejo de errores
```python
import os
import glob
from pypdf import PdfReader, PdfWriter
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def batch_process_pdfs(input_dir, operation='merge'):
    pdf_files = glob.glob(os.path.join(input_dir, "*.pdf"))

    if operation == 'merge':
        writer = PdfWriter()
        for pdf_file in pdf_files:
            try:
                reader = PdfReader(pdf_file)
                for page in reader.pages:
                    writer.add_page(page)
                logger.info(f"Processed: {pdf_file}")
            except Exception as e:
                logger.error(f"Failed to process {pdf_file}: {e}")
                continue

        with open("batch_merged.pdf", "wb") as output:
            writer.write(output)

    elif operation == 'extract_text':
        for pdf_file in pdf_files:
            try:
                reader = PdfReader(pdf_file)
                text = ""
                for page in reader.pages:
                    text += page.extract_text()

                output_file = pdf_file.replace('.pdf', '.txt')
                with open(output_file, 'w', encoding='utf-8') as f:
                    f.write(text)
                logger.info(f"Extracted text from: {pdf_file}")

            except Exception as e:
                logger.error(f"Failed to extract text from {pdf_file}: {e}")
                continue
```

### Recorte avanzado de PDF
```python
from pypdf import PdfWriter, PdfReader

reader = PdfReader("input.pdf")
writer = PdfWriter()

# Recortar página (left, bottom, right, top en puntos)
page = reader.pages[0]
page.mediabox.left = 50
page.mediabox.bottom = 50
page.mediabox.right = 550
page.mediabox.top = 750

writer.add_page(page)
with open("cropped.pdf", "wb") as output:
    writer.write(output)
```

## Consejos de optimización de rendimiento

### 1. Para PDFs grandes
- Usá enfoques de streaming en lugar de cargar todo el PDF en memoria
- Usá `qpdf --split-pages` para dividir archivos grandes
- Procesá páginas individualmente con pypdfium2

### 2. Para extracción de texto
- `pdftotext` es el más rápido para extracción de texto plano
- Usá pdfplumber para datos estructurados y tablas
- Evitá `pypdf.extract_text()` para documentos muy grandes

### 3. Para extracción de imágenes
- `pdfimages` es mucho más rápido que renderizar páginas
- Usá baja resolución para vistas previas, alta resolución para salida final

### 4. Para rellenar formularios
- pdf-lib mantiene la estructura del formulario mejor que la mayoría de las alternativas
- Pre-validá los campos del formulario antes de procesar

### 5. Manejo de memoria
```python
# Procesar PDFs en chunks
def process_large_pdf(pdf_path, chunk_size=10):
    reader = PdfReader(pdf_path)
    total_pages = len(reader.pages)

    for start_idx in range(0, total_pages, chunk_size):
        end_idx = min(start_idx + chunk_size, total_pages)
        writer = PdfWriter()

        for i in range(start_idx, end_idx):
            writer.add_page(reader.pages[i])

        # Procesar chunk
        with open(f"chunk_{start_idx//chunk_size}.pdf", "wb") as output:
            writer.write(output)
```

## Troubleshooting de problemas comunes

### PDFs cifrados
```python
# Manejar PDFs protegidos con contraseña
from pypdf import PdfReader

try:
    reader = PdfReader("encrypted.pdf")
    if reader.is_encrypted:
        reader.decrypt("password")
except Exception as e:
    print(f"Failed to decrypt: {e}")
```

### PDFs corruptos
```bash
# Usar qpdf para reparar
qpdf --check corrupted.pdf
qpdf --replace-input corrupted.pdf
```

### Problemas de extracción de texto
```python
# Fallback a OCR para PDFs escaneados
import pypdfium2 as pdfium
import pytesseract

def extract_text_with_ocr(pdf_path):
    text = ""
    pdf = pdfium.PdfDocument(pdf_path)
    for n in range(len(pdf)):
        page = pdf[n]
        image = page.render(scale=200 / 72).to_pil()
        page.close()
        text += pytesseract.image_to_string(image)
    pdf.close()
    return text
```

