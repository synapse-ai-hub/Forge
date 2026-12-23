# Referencia: formatos y números (XLSX)

## Cómo la tool interpreta las celdas

La tool `docs_create` (format `xlsx`) convierte cada celda de tabla así:

| Texto en el contenido | Celda resultante |
|---|---|
| `150000`, `-300`, `42` | Número entero, formato `#,##0` |
| `12.5`, `-0.75` | Número decimal, formato `#,##0.00` |
| Cualquier otro texto (`$ 1500`, `150.000`, `15%`, `01/02/2026`) | Texto tal cual |

Consecuencias prácticas:

- **Montos**: escribí `150000`, nunca `$ 150.000`. La unidad va en el encabezado: `Precio (ARS)`, `Monto (USD)`.
- **Decimales**: separador decimal `.` (punto). `12,5` queda como texto.
- **Porcentajes**: `15%` queda texto. Si el usuario necesita el porcentaje operable, aclará que va como texto o pedí el valor decimal (`0.15`) y encabezado `Tasa`.
- **Fechas**: como texto (`2026-01-15` se lee bien en Excel y se ordena). No intentes forzar formato fecha desde el contenido.
- La fila de encabezado nunca se convierte a número, aunque parezca numérica.
- Los números fuera de tablas (párrafos, ítems) siempre quedan como texto: solo las celdas de tabla se convierten.

## Formatos aplicados

- Enteros: `#,##0` (miles con coma, sin decimales).
- Decimales: `#,##0.00` (miles con coma, dos decimales).
- Negativos: signo `-` delante (la tool no aplica formato de negativos entre paréntesis).
- No hay formato de moneda ni de porcentaje desde el contenido: si el usuario los necesita, la planilla queda con números pelados y la unidad en el encabezado, y se lo aclara.

## Casos borde

| Escribís | Queda | Querías |
|---|---|---|
| `150.000` | Texto | `150000` |
| `$150000` | Texto | `150000` + encabezado `Precio ($)` |
| `12,5` | Texto | `12.5` |
| `15%` | Texto | `15` + encabezado `Tasa (%)`, o `0.15` |
| `00123` | Número `123` | Si el código importa con ceros, es texto: agregá un espacio o letra (`C-00123`) |
| `1e6` | Texto | `1000000` |

## QA de números

1. Todos los montos/cantidades como números puros (sin `$`, sin miles, sin `%`, decimales con punto).
2. Encabezados con unidad cuando aplica (`Precio (USD)`).
3. Códigos con ceros a la izquierda protegidos como texto (`C-00123`).
4. Ningún número "importante" escondido en un párrafo (fuera de tabla queda texto).
