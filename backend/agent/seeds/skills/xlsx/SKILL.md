---
name: xlsx
description: "Crear, leer, editar y manipular planillas de cálculo (.xlsx, .xlsm, .xltx, .csv, .tsv): agregar columnas, computar fórmulas, dar formato, armar gráficos, limpiar datos tabulares y convertir entre formatos tabulares. No usar si el entregable principal es un documento de Word, un reporte HTML, un script Python suelto ni una integración con Google Sheets."
triggers: xlsx, xlsm, xltx, csv, tsv, planilla, planilla de cálculo, spreadsheet, hoja de cálculo, excel, archivo de excel, workbook, abrir planilla, crear planilla, editar planilla, fórmula, fórmula de excel, gráfico de excel, modelo financiero, presupuesto, proyección, valoración
license: Complete terms in LICENSE.txt
metadata:
  adapted-from: "Anthropic xlsx skill (github.com/anthropics/skills), Apache-2.0"
  modified-by: "SYNAPSE AI SAS for synapseForge - see NOTICE in this folder"
---

# Creación, edición y análisis de XLSX


Un `.xlsx` es un paquete OOXML. Elige tu enfoque según la tarea:

| Tarea | Enfoque |
|---|---|
| **Crear** o **editar** con fórmulas/formato | `openpyxl` — ver trampas abajo |
| **Datos masivos** de entrada o salida | `pandas` (`read_excel`, `to_excel`) |
| **Vista rápida** de una hoja | `shell` con `markitdown <ruta abs>` — `## SheetName` por hoja; también lee `.xlsm`. Sin coordenadas de celda, así que no planees ediciones desde ahí |
| **Leer** un modelo (fórmulas *y* valores) | dos pasadas de `load_workbook` — ver trampas |

> Ejecutá los scripts de esta skill con la tool `script`, pasando la ruta relativa dentro de `scripts/` (ej. `recalc.py`, `office/soffice.py`) y los argumentos en `args`. Los archivos que reciben como argumento van siempre con su **ruta absoluta real**: la del archivo con el que estás trabajando (nunca una ruta relativa ni una ruta de ejemplo).
>
> La tool `script` solo ejecuta archivos de `scripts/` de esta skill, y su directorio de trabajo es esa misma carpeta `scripts/`: una ruta relativa de salida terminaría ahí. Por eso **todas las rutas de entrada y salida van absolutas**.
>
> Las guías de `references/` se leen con la tool `reference`, pasando `skill="xlsx"` y `file="references/<archivo>.md"`.
>
> Lo que no es un script de la skill va con la tool `shell`: `markitdown`, `node`, `npm install` como fallback, y cualquier comando que no sea un script de `scripts/`.

## Scripts

| Script | Args | Qué hace |
|---|---|---|
| `recalc.py` | `<ruta abs archivo.xlsx|.xlsm> [timeout_seconds]` | Recalcula las fórmulas del libro vía LibreOffice (sobre una copia). Devuelve JSON con `status` (`success` \| `errors_found`), `total_formulas`, `total_errors` y `error_summary` |
| `office/soffice.py` | `--headless --convert-to <fmt> <ruta abs archivo> [--outdir <dir>]` | Wrapper de LibreOffice — `soffice` pelado se cuelga en sandbox; agrega `--outdir` y `-env:UserInstallation` automáticamente |

## Crear y editar planillas — trampas comunes

- **Leer un modelo requiere dos cargas.** `data_only=True` rinde valores cacheados con las fórmulas desaparecidas; el default rinde strings de fórmula sin valores. Una pasada no puede darte las dos cosas.
- **`data_only=True` es destructivo si guardás.** Ese libro no tiene fórmulas, así que guardarlo reemplaza cada una con un literal — permanentemente.
- **`data_only=True` sobre un archivo que openpyxl acaba de escribir devuelve `None` en todos lados** — corré `recalc.py` primero. (Una fórmula cuyo resultado es `""` también se lee como `None`.)
- **Celdas combinadas: escribí solo el ancla superior izquierda.** Toda otra celda del rango es una `MergedCell` cuyo `.value` es de solo lectura.
- **`.xlsm` pierde sus macros salvo que pases `keep_vba=True`** a `load_workbook`.
- **Un nombre de hoja con un espacio debe ir entre comillas** en una referencia entre hojas: `='Assumptions Inputs'!$B$5`. Sin comillas, evalúa a `#VALUE!`.
- **Guardar un archivo subido pierde sus cuadros de texto, formas y slicers.** Primero buscá `<xdr:sp ` (con el espacio) en `xl/drawings/` y mirá si hay una parte `xl/slicers/`; si encontrás, decile al usuario o editá el XML de la hoja directamente.
- **Nada remienda un libro malformado**: una comilla sin cerrar en un número de formato (`'0.00 "USD'`), un nombre definido que arranca con `=`, o encabezados de tabla duplicados o vacíos se guardan tal cual, y Excel puede ofrecer reparar el archivo.
- **Texto de celda parcialmente en negrita o itálica se aplana** salvo con `load_workbook(rich_text=True)`; ese `.value` es entonces un `CellRichText`, no un `str`.
- **Cada fórmula nueva necesita su propio `number_format`** (fecha, %, moneda): nada lo infiere, así que una fecha se muestra como `45337` y 30% como `0.3`.
- **En cada gráfico nuevo configurá `chart.roundedCorners = False`, `.overlay = False` en su leyenda y en cada título que le hayas dado (`chart.legend`, `chart.title`, `chart.x_axis.title`…), y, si tiene ejes (no pie ni doughnut), `chart.x_axis.delete = False` y `chart.y_axis.delete = False`**, o Excel puede dibujar el título o la leyenda sobre el plot, redondear el marco, o no dibujar ejes.
- **Con un `DateAxis`, configurá `chart.y_axis.crossAx = 500`**, o Excel puede ofrecer reparar el archivo.

## Verificar (obligatorio)

`openpyxl` escribe las fórmulas como strings **sin valores cacheados**. Hasta que recalculás, toda celda con fórmula se lee como `None` para cualquier cosa que lea valores cacheados — `pandas`, `load_workbook(data_only=True)`, y la mayoría de los previewers.

Tool `script` (skill `xlsx`, script `recalc.py`), args `<ruta abs archivo.xlsx|.xlsm>` con timeout opcional `timeout_seconds` (default 30 s).

LibreOffice computa las fórmulas **sobre una copia**, solo sus valores van a tu archivo, y obtenés JSON: `status` (`success` | `errors_found`), `total_formulas`, `total_errors`, y un `error_summary` que nombra hasta 100 celdas por tipo de error (`locations_truncated` dice cuántas retuvo — confiá en `total_errors`, no en el largo de la lista). Corregí lo que nombra y corré de nuevo. **JSON con una clave `error` en lugar de `status` significa que no se recalculó nada**, y solo ese caso sale con código distinto de cero — `errors_found` sale con código 0, así que nunca trates una salida limpia como libro limpio.

**Un recalc verde prueba que tus fórmulas *evalúan*, no que son *correctas*.** Un rango off-by-one o una referencia a la fila equivocada da un archivo limpio, sin errores, con números equivocados. Escribí 2-3 fórmulas primero y verificá que traigan los valores esperados, antes de construir una grilla completa.

**`not_computed` lista fórmulas que LibreOffice no puede evaluar, incluso en `success`**: una función que no tiene (`_xlfn.XLOOKUP`, `_xlfn.LET`…) o un link a otro libro (`='[1]Returns Analysis'!$B$2`). Conservan lo que tenían: después de un save de `openpyxl`, nada, hasta que Excel las abra. Para sus números antes, leé el original con `data_only=True`; conservá las fórmulas. Una fórmula sana que depende de una listada, directa o indirectamente, también reporta `#NAME?`: dejalo y decile al usuario. Una celda que testea una (`IFERROR(B1,0)`) recibe el fallback de LibreOffice, y un valor conservado puede estar desactualizado: decilo.

**Verificá contra el original:** si creés que un error es anterior a vos, probalo: cargá el **original** con `data_only=True` y mirá esa celda. Un error que introdujiste se ve exactamente igual que uno heredado.

## Editar archivos existentes

- **Usá fórmulas, nunca resultados hardcodeados.** Escribí `sheet['B10'] = '=SUM(B2:B9)'`, no el total calculado en Python. La hoja debe recalcularse cuando cambian sus inputs.
- **Seguí la spec del usuario al pie de la letra.** Nombres de pestaña exactos, encabezados de columna exactos, y la fórmula que explicitó. Un rediseño que calcula otra cosa falla, aunque sea elegante.
- **Documentá cada supuesto y número hardcodeado** donde el lector lo vea — un comentario de celda, o una celda adyacente al final de una tabla. Citá una fuente real cuando exista (`Source: Company 10-K, FY2024, Page 45, Revenue Note, [SEC EDGAR URL]`); cuando el número vino del usuario, decilo llanamente.
- **Un libro que *vos creás* para que alguien complete** necesita una leyenda corta que nombre qué celdas editar, y una fila de ejemplo con valores realistas mostrando el formato esperado. Nunca agregues esa fila a un archivo que te pidieron *editar*.
- **Editar un archivo existente: igualá sus convenciones exactamente.** Ellas sobrescriben toda directriz de acá. Encontrá primero sus celdas de input designadas — una fuente de color distinta, relleno o sombreado las marcan — escribí solo ahí, y dejá intacta toda fórmula existente.

## Templates (si aplica)

Si el contexto incluye una sección **Templates**, revisala antes de generar el libro. Cargá el YAML con la tool `template` y mapeá sus claves — fuentes, tamaños, colores, formatos de número — a las opciones de `openpyxl` y a la paleta de tu libro. Si hay conflicto entre el template del usuario y las convenciones de [Modelos financieros](#modelos-financieros), el template del usuario gana.

## Modelos financieros

Salvo que el usuario diga otra cosa, o el archivo existente ya haga otra cosa.

**Color:** texto azul (`0,0,255`) para inputs hardcodeados y palancas de escenario · negro para fórmulas · verde (`0,128,0`) para links a otra hoja · rojo (`255,0,0`) para links a otro archivo · relleno amarillo (`255,255,0`) para supuestos clave y celdas que el usuario debe completar.

**Números:** moneda `$#,##0`, con la unidad nombrada en el encabezado (`Revenue ($mm)`) · ceros renderizados como `-`, incluso en porcentajes (`$#,##0;($#,##0);-`) · negativos entre paréntesis · porcentajes `0.0%`, **guardados como fracciones** (`0.15` rinde `15.0%`; guardar `15` rinde `1500.0%`) · múltiplos de valuación `0.0x` · años como texto (`"2024"`, nunca `2,024`).

**Estructura:** cada supuesto en su propia celda etiquetada, referenciado por las fórmulas que lo usan (`=B5*(1+$B$6)`, nunca `=B5*1.05`) · fórmulas consistentes a través de cada período de proyección, porque una celda editada suelta a mitad de fila es el error silencioso más común · guardá denominadores que puedan ser cero.

## QA (requerido)

1. **Recalculá** con `recalc.py` (tool `script`) y confirmá que no hay `error` ni `errors_found` inesperados.
2. **Leé el resultado con `data_only=True`** y confirmá que los valores cacheados coinciden con lo esperado (no solo que no haya errores de fórmula).
3. **Comprobá contra el original:** ningún cálculo heredado cambió, ninguna fórmula nueva rompió referencias, y los `not_computed` (si los hay) son aceptables para el usuario.

## Dependencias

Las bibliotecas ya están instaladas en el entorno: no ejecutes `pip install` para usarlas. Sólo si la importación falla, instalá lo que falte con la tool `shell`.

- Python: `openpyxl`, `pandas`, `markitdown` (solo si usás vista rápida)
- Binario externo: LibreOffice (`soffice`), solo para recálculo y conversión; `office/soffice.py` lo busca en el PATH y en las rutas de instalación por defecto de Windows. Si no está, crear, leer y validar planillas funciona igual.
