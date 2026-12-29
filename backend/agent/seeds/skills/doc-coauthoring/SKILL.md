---
name: doc-coauthoring
description: "Escribir documentos largos en coautoría con el usuario: propuestas, specs técnicas, documentos de decisión, RFCs y documentación estructurada parecida. Usala cuando el pedido sea redactar un documento sustantivo (no un mensaje corto) y convenga construirlo por etapas — contexto, esquema, redacción iterativa y revisión — en vez de entregar un texto cerrado de una sola vez."
license: Apache-2.0
triggers: escribir un documento, redactar una propuesta, crear una spec, documentar una decisión, PRD, design doc, RFC, poner por escrito
---

# Coautoría de documentos

Esta skill convierte un pedido de escritura en un trabajo por etapas sobre un único documento, construido junto al usuario. La idea no es generar el texto completo de una vez y entregarlo: es acordar primero qué tiene que decir y para quién, acordar después el orden de las partes, y recién entonces redactar sección por sección, iterando sobre el mismo archivo hasta dejarlo cerrado.

Si el usuario solo quiere un texto rápido (un mail, un párrafo, una respuesta breve), no hace falta esta skill: escribilo directo.

## 0. Encuadre inicial

Antes de escribir una línea, confirmá en una sola pasada corta:

- **Qué documento es** y para qué se va a usar (decidir, informar, instruir, registrar).
- **Quién lo lee**: rol, nivel técnico y qué tiene que poder hacer/decidir después de leerlo.
- **Extensión y formato esperados**, si el usuario los tiene en mente.

Si en tu contexto aparece una sección **Templates** (templates disponibles del proyecto), revisala: si alguna aplica al pedido, cargala con la tool `template` pasando su nombre (sin extensión) y usala como fuente de estilo — estructura, tono, encabezados y formato de ese template pasan a ser las reglas del documento. Si no hay template aplicable, el estilo se acuerda con el usuario (formal/informal, técnico/divulgado, con o sin secciones fijas).

Cerrá el encuadre con una propuesta de una línea («te propongo armar X para Y, con Z secciones») y pedí confirmación o ajuste. Recién con eso acordado se pasa al contexto.

## 1. Mapa de contexto

El documento se escribe con lo que el usuario sabe, no con lo que vos suponés. Armá el mapa preguntando **de a poco**: primero las preguntas que cambian la estructura (audiencia, decisión que habilita, alcance, restricciones), y después el detalle. No dispares un cuestionario de veinte preguntas juntas.

Fuentes de contexto que podés aprovechar, según el caso:

- Material que el usuario pega directamente en el chat.
- Archivos del workspace que el usuario referencia por ruta absoluta real.
- Documentos o guías que ya existan como referencias de otra skill o del proyecto.

Reglas de esta etapa:

- Si falta un dato crítico y el usuario no lo tiene, **marcalo como supuesto explícito** en el documento (o en una lista de supuestos al principio) en vez de rellenarlo con invenciones.
- Si hay decisiones ya tomadas, registralas tal cual: el documento las fundamenta, no las reabre.
- Cerrá el mapa con un resumen de 4-6 líneas (propósito, audiencia, puntos obligatorios, restricciones) y pedí que lo corrija si algo quedó mal entendido. Este resumen es el contrato del resto del trabajo.

## 2. Esquema acordado

Proponé el índice completo antes de redactar: título tentativo y una línea por sección diciendo qué resuelve esa sección para el lector. Dos o tres alternativas de estructura si el documento es grande y hay un orden realmente defendible de más de una manera; si el orden es obvio, una sola propuesta alcanza.

El usuario aprueba, achica o reordena. El esquema acordado manda: si en la redacción aparece material que no entra en ninguna sección, va a una lista de "fuera del documento" que se muestra al final, no se cuela en cualquier parte.

## 3. Redacción por secciones

Creá el archivo del documento en el workspace (ruta absoluta real) con el esquema como esqueleto, y trabajá **una sección por vez**, siempre sobre ese mismo archivo. Para cada sección, este ciclo:

1. **Enfoque**: ofrecé 2-3 maneras de encararla (qué incluir, qué orden interno, qué tono) cuando haya una decisión real; una sola propuesta breve alcanza cuando no la hay.
2. **Selección**: el usuario elige o mezcla; sus elecciones mandan sobre tu criterio.
3. **Borrador**: escribí la sección completa y guardala en el archivo.
4. **Ajuste**: pedí correcciones puntuales y aplicalas sobre el texto guardado, sin reescribir secciones ya aprobadas salvo que el usuario lo pida.

Si el usuario aprueba una sección, se congela: los cambios posteriores en secciones vecinas solo la tocan si hay una inconsistencia concreta, y se avisa antes de tocarla.

## 4. Revisión completa

Con todas las secciones aprobadas, leé el documento entero de corrido y buscá, en este orden:

- **Coherencia**: que el orden siga la lógica prometida en el esquema y que ninguna sección contradiga a otra.
- **Consistencia**: mismos términos para las mismas cosas, mismo tono, mismo formato de encabezados/tablas/listas en todo el documento (y contra el template, si se usó uno).
- **Huecos**: afirmaciones sin respaldo en el contexto relevado, decisiones mencionadas pero no fundamentadas, preguntas del lector que nadie responde.
- **Ruido**: párrafos que repiten lo que otra sección ya dijo; se fusionan o se cortan, no se dejan "por las dudas".

Presentá las observaciones como lista corta y accionable. Las correcciones se aplican y se vuelve a mostrar solo el fragmento cambiado, no el documento entero.

## 5. Entrega

- Dejá el documento final en su ruta definitiva (la acordada con el usuario; si no se acordó, proponé una ruta absoluta en el workspace y confirmá antes de mover nada).
- Entregá un resumen breve: qué quedó afuera y por qué, qué supuestos quedaron explícitos, y qué puntos convendría que revise una persona con acceso al contexto que vos no tuviste.
- Si el documento necesita convertirse (PDF, DOCX, etc.), eso es trabajo de la skill correspondiente (`pdf`, `docx`): derivá el pedido ahí en vez de improvisar la conversión.

## Reglas de trabajo

- Preguntá de a poco y mostrá avance seguido: el usuario tiene que poder corregir el rumbo en cada etapa, no descubrir desvíos al final.
- Nunca inventes datos, citas, cifras ni decisiones: lo que no está en el contexto se marca como supuesto o se pregunta.
- Iterá sobre el archivo guardado; no reescribas el documento completo en cada ajuste.
- Si el usuario se apura y pide el texto completo de una vez, salí del flujo por etapas sin drama: usá el mapa de contexto disponible, el esquema si existe, y entregá el documento marcando los supuestos.
