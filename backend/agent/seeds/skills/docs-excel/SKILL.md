---
name: docs-excel
description: Crear planillas Excel (.xlsx) con la tool docs_create (format xlsx) para presupuestos, cotizaciones, listados de precios e inventarios con tablas. Usar cuando el usuario pide una planilla, excel o tabla editable.
triggers: excel, xlsx, planilla, spreadsheet, cotización en excel, presupuesto en excel, inventario
---

# Planillas Excel con docs_create

Creá la planilla llamando a la tool `docs_create` con `format` en `xlsx`. La tool arma una hoja desde el contenido: las tablas markdown se convierten en grillas de celdas con bordes y encabezado relleno, los títulos en filas con estilo. El template (si se pasa) aporta solo fuentes y colores: Excel no tiene layout paginado (sin header, footer ni márgenes).

## Contrato de la tool

- `content` (string): tablas markdown como estructura principal; `# `/`## `/`### `, `- ` y párrafos como filas de texto.
- `output_path` (string): ruta absoluta terminada en `.xlsx`, directorio existente.
- `title` (string, opcional): título de la hoja (primera fila con estilo grande; también nombre de la hoja, máx. 31 caracteres).
- `template` (string, opcional): template Excel permitido; aporta fuente, colores y relleno del encabezado de tabla.
- La tool verifica reabriendo la planilla (título y primer texto presentes en alguna celda).

## Números como números (regla clave)

- Escribí los valores numéricos **sin formato**: sin `$`, sin separadores de miles, sin `%`. Ejemplo: `150000`, `12.5`, `-300`.
- La tool los guarda como números reales con formato `#,##0` (enteros) o `#,##0.00` (decimales). La planilla queda operable: el usuario puede sumar, promediar o aplicar fórmulas en Excel.
- `150.000`, `$ 150000` o `15%` quedan como texto y no se pueden operar. La unidad va en el encabezado: `Precio (USD)`, `Cantidad (unidades)`, `Tasa (%)`.
- Decimales con punto (`12.5`), nunca con coma (`12,5` queda texto).
- Fechas como texto ISO (`2026-01-15`): se leen bien y se ordenan.

## Totales y fórmulas

- La tool **no** escribe fórmulas desde el contenido: los valores van tal cual están en la tabla.
- No inventes totales. Si el usuario pide un total y los datos están, calculalo y ponelo como fila final `Total` con el número correcto. Si falta un dato, preguntá antes de crear.

## Estructura

- Primera fila de cada tabla = encabezado (negrita + relleno del template o gris claro por defecto).
- Ancho de columna automático por contenido (mín. 10, máx. 60): textos cortos en celdas, descripciones largas en filas de texto fuera de la tabla.
- Seguí la especificación del usuario literalmente: nombres de columnas y orden tal cual los pidió.

## Template

- Si hay un template Excel permitido, pasalo en `template`.
- Si no estás seguro de cuál usar, revisá los disponibles con la tool `template` y elegí el de planillas.

## Referencias

- `references/formatos-y-numeros.md` — cómo la tool interpreta cada celda, formatos aplicados y casos borde.
- `references/estructura-y-totales.md` — estructura de la hoja, secciones, anchos, totales sin fórmulas y QA.
