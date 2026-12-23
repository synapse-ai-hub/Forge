# Referencia: estructura del deck (PPTX)

## Mapeo contenido → diapositivas

La tool `docs_create` (format `pptx`) genera un deck 16:9 (13.333" × 7.5") con esta lógica:

| Contenido | Diapositiva |
|---|---|
| `title` o primer `# ` | Diapositiva de título (el primer párrafo va como subtítulo) |
| Cada `## ` (y cada `# ` posterior) | Diapositiva de título + contenido |
| `- ` y párrafos | Bullets del cuerpo |
| `### ` | Bullet destacado en negrita |
| Tabla markdown | Diapositiva de tabla (título = sección actual) |
| `![alt](src)` en el texto | Imagen embebida en la diapositiva actual |

- Márgenes de 0.5" en todos los lados; el contenido nunca toca el borde.
- Una sección `## ` sin contenido genera una diapositiva solo con título: evitalo, completá la sección o no la declares.
- Si el contenido no tiene ningún `## `, todo va a una única diapositiva de contenido: para decks reales, usá secciones.
- El primer párrafo después del título principal se usa como subtítulo de la diapositiva inicial: que sea una frase corta de contexto, no un párrafo largo.

## Orden recomendado de un deck

1. Diapositiva de título (automática).
2. Resumen ejecutivo: la idea principal primero, en 3-5 bullets cortos.
3. Secciones de desarrollo (una por tema, con su `## `).
4. Datos: tablas en sus propias diapositivas cuando hay números que mostrar.
5. Cierre: conclusión y próximos pasos en una última sección.

No todo deck necesita todas las partes: un deck corto puede ser título + 2-3 secciones + cierre. Lo que no debe faltar es que cada diapositiva tenga un mensaje propio.

## Cantidad de diapositivas

- Regla práctica: ~1-2 minutos por diapositiva si se presenta en vivo. Un deck de 10 minutos son 5-8 diapositivas de contenido.
- Si una sección tiene mucho contenido, dividila en dos secciones (`## `) en vez de amontonar bullets.
- Si dos secciones juntas tienen 1-2 bullets cada una, probablemente son una sola diapositiva.

## QA de estructura

1. Ninguna sección `## ` vacía.
2. Subtítulo inicial corto (una frase, no un párrafo).
3. Cada diapositiva con un solo mensaje; títulos sin punto final.
4. Orden lógico: resumen → desarrollo → datos → cierre.
5. Sin diapositivas duplicadas en contenido (dos secciones que dicen lo mismo se fusionan).
