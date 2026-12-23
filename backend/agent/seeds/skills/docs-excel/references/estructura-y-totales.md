# Referencia: estructura y totales (XLSX)

## Estructura de la hoja

- Nombre de la hoja = `title` (máx. 31 caracteres, lo recorta la tool). Título corto y descriptivo.
- Fila 1: título con estilo h1 del template (o tamaño grande por defecto), fila 2 en blanco.
- Cada tabla markdown = grilla con bordes finos; primera fila con negrita y relleno (`th` del template o gris claro por defecto).
- `# `/`## `/`### ` y párrafos = filas de texto en la columna A, con el estilo correspondiente. Úsalos para separar secciones dentro de la misma hoja.
- `- ` ítems = filas de texto con viñeta `•` delante.

## Anchos de columna

- Se calculan por el contenido más largo de cada columna (mín. 10, máx. 60 caracteres).
- Una celda con texto largo ensancha toda la columna: en tablas, textos cortos; las descripciones largas van en filas de texto fuera de la tabla o en una columna de observaciones con frases breves.
- Si una columna queda en 60 (el máximo), el texto se corta visualmente en Excel pero el valor completo sigue en la celda.

## Totales (sin fórmulas)

- La tool **no** escribe fórmulas: todo valor viene del contenido. Esto es una limitación conocida de `docs_create` en formato xlsx.
- Si el usuario pide un total: calculalo vos desde los datos de la tabla y agregá una fila final `Total` con el número correcto (sin formato, como el resto de los valores).
- Verificá la cuenta antes de crear: sumá la columna completa, no solo las primeras filas.
- Si falta un dato para calcular, preguntá antes de crear. Nunca pongas un total estimado ni parcial sin aclarar.
- Si el usuario necesita fórmulas vivas en Excel (que recalculen al cambiar valores), aclará que `docs_create` no las escribe: la planilla lleva los valores calculados.

## Template Excel

- Aporta: fuente del cuerpo, color de título (h1), color de texto, color de resaltado (`strong`) y relleno del encabezado de tabla (`th`).
- No aporta layout: no hay header, footer, logo ni márgenes en Excel.
- Si hay varios templates permitidos, revisalos con la tool `template` y elegí el de planillas.

## QA antes de entregar

1. Título de hoja corto (≤ 31 caracteres) y descriptivo.
2. Encabezados claros, con unidad cuando aplica.
3. Fila de total presente solo si fue pedida, y verificada contra la suma de la columna.
4. Textos de celda cortos (columnas legibles sin scroll horizontal excesivo).
5. `output_path` termina en `.xlsx`, ruta absoluta, directorio existente.
6. Si la tool devolvió error de verificación, corregí el contenido y reintentá una vez.
