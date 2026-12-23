# Referencia: imágenes en documentos (PDF/DOCX)

## Formato en el contenido

- Sintaxis: `![alt](src)` dentro de un párrafo o en su propia línea.
- `src` aceptados:
  - URL completa: `https://ejemplo.com/imagen.png`
  - Ruta absoluta local: `C:\ruta\imagen.jpg` o `/ruta/imagen.png`
  - Data URI: `data:image/png;base64,...` (útil para imágenes generadas o adjuntas)
- Formatos de imagen: PNG, JPG, GIF, BMP, WEBP (los que Pillow abre). SVG no se embebe en DOCX.
- El `alt` no se imprime en PDF/DOCX: es solo texto alternativo. No uses el alt para comunicar contenido visible.

## Cómo se dimensionan

- PDF: el tamaño en píxeles se convierte a puntos (96 dpi). Una imagen de 960px de ancho ocupa ~720pt (más que una página A4): si la imagen es grande, el template puede recortarla o desbordar. Para logos y fotos de documento, preferí imágenes de ancho ≤ 800px salvo que el template declare otro tamaño.
- DOCX: el tamaño en píxeles se convierte a EMU con la misma escala. Mismo criterio de ancho.
- La tool no recorta ni ajusta al ancho de página en PDF/DOCX: el tamaño que trae la imagen es el que se imprime. Verificá el tamaño antes de crear.

## Fallas típicas

| Síntoma | Causa probable | Acción |
|---|---|---|
| La tool falla al generar | `src` inexistente o URL caída | Verificar que la URL/ruta responda antes de llamar |
| Imagen gigante que desborda la página | Imagen de alta resolución sin redimensionar | Pedir/usar una versión más chica o recortada |
| Imagen no aparece | `src` parcial (solo nombre de archivo) | Usar URL completa, ruta absoluta o data URI |
| DOCX no abre la imagen | Formato no soportado (SVG) | Convertir a PNG/JPG antes de crear |

## Reglas prácticas

- Una imagen por párrafo propio, con línea en blanco antes y después.
- No uses imágenes decorativas sin propósito en documentos formales (presupuestos, contratos): solo las que el usuario pidió o las del template (logo).
- Si la imagen es esencial y no tenés un `src` válido, pedila antes de crear el documento.
