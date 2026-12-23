# Referencia: tablas y estructura (PDF/DOCX)

## Jerarquía de títulos

- `# ` una sola vez al principio (título principal). Si además pasás `title`, la tool lo renderiza como h1: no dupliques el mismo título en `title` y en el primer `# `.
- `## ` para secciones, `### ` para subsecciones. Nunca saltes de `#` a `###` sin pasar por `##`.
- Títulos cortos y sin punto final. Un título que ocupa dos líneas en el documento suele ser demasiado largo.

## Listas

- Un ítem = una idea. Si un ítem necesita más de dos líneas, probablemente es un párrafo: sacalo de la lista.
- Listas largas (más de ~8 ítems) se leen mejor como tabla o como párrafos con subtítulo.
- No mezcles en la misma lista ítems de distinto nivel (ej. condiciones y precios): separá en dos listas con subtítulo propio.

## Tablas

- Siempre con fila de encabezado y fila separadora `|---|---|`.
- Columnas cortas y claras: el encabezado lleva la unidad cuando aplica (`Precio (USD)`).
- Filas cortas se completan con vacíos; filas largas se truncan. Contá las celdas de cada fila antes de crear.
- Una tabla muy ancha (más de 5-6 columnas) desborda en papel: dividila en dos tablas o reducí columnas.
- En DOCX la primera fila lleva sombreado del template; en PDF el estilo de tabla sale del CSS del template. Sin template, ambas usan estilos por defecto legibles.

## Documentos largos

- El contenido fluye entre páginas: no hay saltos de página manuales desde el contenido. Estructurá con títulos para que el lector se ubique.
- Cada sección debe entenderse sin depender de la anterior: nada de "como se mencionó arriba" sin repetir el dato clave.
- Para presupuestos e informes: orden recomendado — título, resumen corto (1 párrafo), detalle en secciones/tablas, condiciones o cierre.

## QA de estructura

1. Un solo `# ` principal; `##`/`###` en orden y sin saltos.
2. Listas de una idea por ítem; sin párrafos disfrazados de ítem.
3. Tablas con encabezado, separador y filas completas (celdas contadas).
4. Ninguna tabla de más de ~6 columnas sin dividir.
5. El documento se entiende leyéndolo de corrido, sin referencias colgantes.
