# Referencia: contenido y templates (PDF/DOCX)

## Contrato de contenido

La tool `docs_create` (format `pdf`/`docx`) parsea `content` como markdown simple:

| Sintaxis | Resultado |
|---|---|
| Párrafo (líneas seguidas, sin blank line) | Párrafo unido con espacios |
| `# Texto` | Título principal (h1 del template) |
| `## Texto` | Subtítulo (h2) |
| `### Texto` | Subtítulo menor (h3) |
| `- Texto` | Ítem de lista |
| `\| A \| B \|` + `\|---\|---\|` | Tabla (primera fila = encabezado) |
| `![alt](src)` | Imagen embebida |

- Las líneas de un párrafo se unen con un espacio: no uses saltos de línea para forzar cortes dentro de un párrafo.
- En tablas, las filas más cortas que el encabezado se completan con celdas vacías; las más largas se truncan al ancho del encabezado.
- La fila separadora (`|---|---|`) es opcional pero recomendada: la tool la reconoce y no la imprime.
- El texto se escapa como HTML: caracteres como `<`, `>` y `&` en el contenido se muestran tal cual, no se interpretan como etiquetas.

## Templates

- `template`: nombre del archivo sin extensión (ej. `presupuesto` para `presupuesto.jinja`), buscado en la carpeta de templates de la config.
- Permiso: el template debe estar permitido para el agente (deny by default). Si la tool responde "Permiso denegado", no reintentes con ese template.
- Variables: el template siempre recibe `titulo` (de `title`) y `contenido` (de `content`). Si declara otras variables obligatorias, la tool las exige en `variables` y corta con error listándolas. Completá con datos del usuario; nunca inventes valores (fechas, CUIT, montos) que no tengas.
- Si hay varios templates permitidos y no sabés cuál aplica, usá la tool `template` para revisarlos y elegir por su descripción antes de crear.
- Sin template: la tool usa márgenes, fuente y tamaños por defecto. El documento sale válido pero sin identidad visual.
- El template define header/footer/logo cuando existen: no repitas esos datos en el contenido (ej. no escribas el nombre de la empresa como primer párrafo si ya va en el header).

## Errores y cómo resolverlos

| Error de la tool | Causa | Acción |
|---|---|---|
| Extensión no coincide con format | `output_path` `.pdf` con format `docx` (o al revés) | Alinear extensión y format |
| Directorio inexistente | La carpeta de `output_path` no existe | Usar una carpeta existente o crearla antes |
| Permiso denegado (template) | Template fuera de los permitidos del agente | Elegir otro permitido o crear sin template |
| Faltan variables | El template exige variables no pasadas | Pasarlas en `variables` con datos reales o preguntar |
| Verificación fallida | Título o primer texto no aparecen en el archivo | Revisar `title`/`content` y reintentar una vez |

## QA antes de entregar

1. Título presente y sin punto final.
2. Cada sección con un mensaje claro; subtítulos en orden (`#` → `##` → `###`, sin saltar niveles).
3. Tablas con encabezado y datos completos (sin filas cortadas).
4. Imágenes con `src` completo y verificable.
5. Ningún dato inventado: precios, fechas, nombres y condiciones salen del usuario o de fuentes que él dio.
6. Si la tool devolvió error de verificación, corregí el contenido y reintentá una vez; si persiste, reportá el error al usuario tal cual.
