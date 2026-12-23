---
name: docs-documentos
description: Crear documentos PDF o DOCX con la tool docs_create (format pdf/docx), con o sin template de la empresa. Usar cuando el usuario pide un documento, informe, presupuesto, contrato, carta o texto formal en PDF/DOCX.
triggers: pdf, docx, documento, informe, presupuesto en pdf, contrato, carta formal, memo
---

# Documentos PDF/DOCX con docs_create

Creá el documento llamando a la tool `docs_create` con `format` en `pdf` o `docx`. La tool carga y parsea el template (márgenes, header, footer, logo, fuentes, colores, estilos de títulos, tablas y listas) y renderiza el contenido. Sin template, usa valores por defecto. El mismo contenido y el mismo template sirven para PDF y DOCX: cambia solo `format` y la extensión de `output_path`.

## Contrato de la tool

- `content` (string, markdown simple): párrafos, `# `/`## `/`### `, `- ` ítems, tablas con pipes, imágenes `![alt](src)`.
- `output_path` (string): ruta absoluta; la extensión debe coincidir con `format` (`.pdf` o `.docx`) y el directorio debe existir.
- `title` (string, opcional): se renderiza con el estilo h1 del template y la tool verifica que aparezca en el archivo.
- `template` (string, opcional): nombre del template sin extensión `.jinja`. Debe estar permitido para el agente.
- `variables` (dict, opcional): variables extra que el template exija además de `titulo`/`content`.
- La tool verifica el archivo generado reabriéndolo (título y primer texto presentes). Si devuelve error, corregí y reintentá una vez; si persiste, reportá el error tal cual.

## Contenido

- Párrafos separados por línea en blanco; las líneas seguidas se unen con un espacio.
- Jerarquía de títulos sin saltar niveles (`#` → `##` → `###`). Un mensaje por sección.
- Listas: un ítem = una idea, corto. Nunca pegues un párrafo entero en un ítem.
- Tablas: siempre con fila de encabezado y fila separadora `|---|---|`. Filas cortas se completan; filas largas se truncan al ancho del encabezado.
- Imágenes: markdown completo `![alt](src)` con `src` URL, ruta absoluta local o data URI. Nunca nombres sueltos ni rutas parciales.

## Templates

- Si hay un template permitido que aplica, pasalo en `template`.
- Si no estás seguro de cuál usar (hay varios), revisá los disponibles con la tool `template` y elegí por su descripción antes de llamar.
- Si el template exige variables extra, pasalas en `variables`. Si la tool responde que faltan, pedíselas al usuario: nunca inventes valores (fechas, CUIT, montos, nombres).
- Template sin permiso: la tool lo rechaza. No insistas; elegí otro permitido o creá sin template.

## Reglas de contenido

- Títulos cortos, sin punto final.
- No inventes datos que el usuario no dio. Si un dato esencial falta, preguntá antes de crear.
- El documento debe poder leerse solo: nada de "como se mencionó arriba" sin el contexto en el texto.

## Referencias

- `references/contenido-y-templates.md` — contrato completo de bloques, templates y variables, y QA.
- `references/imagenes.md` — formatos de imagen aceptados, cómo se dimensionan en PDF y DOCX, y fallas típicas.
- `references/tablas-y-estructura.md` — jerarquía de títulos, listas, tablas y documentos largos.
