# Referencia: imágenes y tablas (PPTX)

## Imágenes

- Sintaxis: `![alt](src)` dentro del texto de la diapositiva.
- `src` aceptados:
  - URL completa: `https://ejemplo.com/imagen.png`
  - Ruta absoluta local: `C:\ruta\imagen.jpg`
  - Data URI: `data:image/png;base64,...`
- Formatos: PNG, JPG, GIF, BMP, WEBP (los que Pillow abre). SVG no se embebe con python-pptx.
- El `alt` no se muestra en la diapositiva: es solo texto alternativo.

## Ajuste a la diapositiva

- La tool ajusta cada imagen a la caja disponible: ancho de contenido (13.333" − 1" de márgenes) × alto restante desde la zona de imagen hasta el margen inferior, conservando proporción. Nunca desborda la diapositiva.
- Consecuencia: una imagen muy alta (vertical) se achica mucho para entrar. Para imágenes protagonistas (verticales o grandes), ponelas en su propia sección con poco o ningún bullet.
- Varias imágenes en la misma diapositiva se apilan hacia abajo dentro de la caja: dos imágenes altas en la misma diapositiva quedan chicas. Una imagen por diapositiva es la regla práctica.
- Un ítem que es solo una imagen (`- ![alt](src)`) no deja bullet vacío: solo se embebe la imagen.

## Fallas típicas

| Síntoma | Causa probable | Acción |
|---|---|---|
| La diapositiva no tiene la imagen | `src` caído o ruta inexistente (la tool la omite y sigue) | Verificar que la URL/ruta responda antes de crear |
| Imagen muy chica | Imagen vertical en una caja horizontal, o varias imágenes juntas | Una imagen por diapositiva, sección propia |
| La tool falla al generar | `src` parcial (solo nombre de archivo) | URL completa, ruta absoluta o data URI |

## Tablas

- Cada tabla markdown genera su propia diapositiva, con el título de la sección actual.
- Primera fila = encabezado (negrita). Columnas: el ancho se reparte en el ancho de contenido de la diapositiva.
- Límite práctico: ≤ 6 filas y ≤ 5 columnas por diapositiva. Una tabla más grande no se pagina sola: se achica o desborda.
- Si la tabla es grande, dividila en dos secciones con títulos distintos (`## Datos generales`, `## Datos por región`).
- Celdas cortas: una celda con una frase larga rompe la legibilidad de toda la tabla.

## QA de imágenes y tablas

1. Cada `src` verificado antes de crear (URL responde o ruta existe).
2. Máximo una imagen protagonista por diapositiva; imágenes verticales en sección propia.
3. Tablas ≤ 6 filas y ≤ 5 columnas, con encabezado y celdas cortas.
4. Ninguna diapositiva que debía llevar imagen quedó sin ella.
