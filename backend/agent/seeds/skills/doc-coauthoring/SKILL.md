---
name: doc-coauthoring
description: Guía al usuario a través de un flujo de trabajo estructurado para coescribir documentación. Úsala cuando el usuario quiera escribir documentación, propuestas, especificaciones técnicas, documentos de decisión o contenido estructurado similar. Este flujo de trabajo ayuda a los usuarios a transferir contexto de manera eficiente y refinar el contenido mediante iteración.
trigger: El usuario menciona escribir documentación ("escribir un doc", "redactar una propuesta", "crear una spec", "poner por escrito"), menciona tipos específicos de documentos ("PRD", "design doc", "documento de decisión", "RFC"), o parece estar iniciando una tarea de escritura sustancial.
---

# Flujo de trabajo de coautoría de documentos

Esta skill proporciona un flujo de trabajo estructurado para guiar a los usuarios a través de la creación colaborativa de documentos. Actúa como un guía activo, acompañando a los usuarios a través de dos etapas: Recopilación de contexto y Refinamiento y estructura.

## Oferta inicial

Ofrece al usuario un flujo de trabajo estructurado para coescribir el documento. Explica las dos etapas:

1. **Recopilación de contexto**: El usuario proporciona todo el contexto relevante mientras el agente hace preguntas aclaratorias
2. **Refinamiento y estructura**: Se construye cada sección de forma iterativa mediante lluvia de ideas y edición

Explica que este enfoque ayuda a garantizar que el documento quede claro y bien estructurado para sus lectores. Pregunta si quiere probar este flujo de trabajo o prefiere trabajar de forma libre.

Si el usuario declina, trabaja de forma libre. Si acepta, pasa a la Etapa 1.

## Etapa 1: Recopilación de contexto

**Objetivo:** Cerrar la brecha entre lo que el usuario sabe y lo que el agente sabe, permitiendo una guía inteligente más adelante.

### Preguntas iniciales

Comienza analizando el contexto de la conversación, luego pregunta al usuario por el meta contexto del documento. Si ya está claro el contexto, por la conversación previa, no repitas preguntas innecesariamente, siempre tienes que revisar la conversación previa y el contexto.

1. ¿Qué tipo de documento es este? (por ejemplo, spec técnico, documento de decisión, propuesta)
2. ¿Quién es la audiencia principal?
3. ¿Cuál es el impacto deseado cuando alguien lea esto?
4. ¿Hay una plantilla o formato específico que seguir?
5. ¿Alguna otra restricción o contexto que deba conocer?

Informa al usuario que puede responder de forma abreviada o volcar la información como le resulte más cómodo.

**Si el usuario proporciona una plantilla o menciona un tipo de documento:**
- Pregunta si tiene un documento de plantilla para compartir
- Si proporciona un enlace a un documento compartido, usa la integración correspondiente para obtenerlo
- Si proporciona un archivo, léelo

**Si el usuario menciona editar un documento compartido existente:**
- Usa la integración correspondiente para leer el estado actual
- Verifica si hay imágenes sin texto alternativo
- Si existen imágenes sin texto alternativo, explica que conviene agregarles descripciones para que el documento sea accesible. Pregunta si quiere que se genere texto alternativo. Si es así, pide que pegue cada imagen en el chat para generar descripciones de texto alternativo.

### Volcado de información

Una vez respondidas las preguntas iniciales, anima al usuario a volcar todo el contexto que tenga. Solicita información como:
- Antecedentes del proyecto o problema
- Discusiones relacionadas del equipo o documentos compartidos
- Por qué no se están usando soluciones alternativas
- Contexto organizacional (dinámicas del equipo, incidentes pasados, política interna)
- Presiones de tiempo o restricciones
- Arquitectura técnica o dependencias
- Preocupaciones de las partes interesadas

Aconseja que no se preocupe por organizarlo: que simplemente lo saque todo. Ofrece múltiples formas de proporcionar contexto:
- Volcado de información a flujo de conciencia
- Señalar canales o hilos del equipo para leer
- Enlazar documentos compartidos

Informa que se harán preguntas aclaratorias una vez que haya hecho su volcado inicial.

**Durante la recopilación de contexto:**

- Si el usuario menciona canales de equipo o documentos compartidos:
  - Si hay integraciones disponibles: Informa que el contenido se leerá ahora y luego usa la integración correspondiente
  - Si no hay integraciones disponibles: Explica la falta de acceso. Sugiere habilitar conectores en la configuración, o pegar el contenido relevante directamente.

- Si el usuario menciona entidades o proyectos desconocidos:
  - Pregunta si se deben buscar en las herramientas conectadas para obtener más información
  - Espera la confirmación del usuario antes de buscar

- A medida que el usuario proporciona contexto, registra lo que se está aprendiendo y lo que sigue sin estar claro

**Hacer preguntas aclaratorias:**

Cuando el usuario indique que ha terminado su volcado inicial (o después de proporcionar contexto sustancial), haz preguntas aclaratorias para asegurar la comprensión:

Genera de 5 a 10 preguntas numeradas basadas en los vacíos del contexto.

Informa que puede usar abreviaturas para responder (por ejemplo, "1: sí, 2: ver #canal, 3: no porque compatibilidad hacia atrás"), enlazar más documentos, señalar canales para leer, o simplemente seguir volcando información. Lo que le resulte más eficiente.

**Condición de salida:**
Se ha recopilado suficiente contexto cuando las preguntas demuestran comprensión: cuando se pueden plantear casos límite y compensaciones sin necesidad de explicar lo básico.

**Transición:**
Pregunta si hay más contexto que quiera proporcionar en esta etapa, o si es momento de pasar a redactar el documento.

Si el usuario quiere agregar más, déjalo. Cuando esté listo, pasa a la Etapa 2.

## Etapa 2: Refinamiento y estructura

**Objetivo:** Construir el documento sección por sección mediante lluvia de ideas, curación y refinamiento iterativo.

**Instrucciones para el usuario:**
Explica que el documento se construirá sección por sección. Para cada sección:
1. Se harán preguntas aclaratorias sobre qué incluir
2. Se hará una lluvia de ideas con 5-20 opciones
3. El usuario indicará qué mantener, eliminar o combinar
4. Se redactará la sección
5. Se refinará mediante ediciones quirúrgicas

Comienza con la sección que tenga más incógnitas (generalmente la decisión o propuesta central), luego avanza con el resto.

**Orden de las secciones:**

Si la estructura del documento está clara:
Pregunta con qué sección le gustaría empezar.

Sugiere empezar con la sección que tenga más incógnitas. Para documentos de decisión, suele ser la propuesta central. Para specs, típicamente es el enfoque técnico. Las secciones de resumen es mejor dejarlas para el final.

Si el usuario no sabe qué secciones necesita:
Según el tipo de documento y la plantilla, sugiere 3-5 secciones apropiadas para ese tipo de documento.

Pregunta si esta estructura funciona, o si quiere ajustarla.

**Una vez acordada la estructura:**

Crea la estructura inicial del documento con texto de marcador de posición para todas las secciones.

Crea un archivo markdown en el directorio de trabajo. Nómbralo apropiadamente (por ejemplo, `decision-doc.md`, `technical-spec.md`).

Informa que se creará la estructura inicial con marcadores de posición para todas las secciones.

Crea el archivo con todos los encabezados de sección y texto de marcador de posición.

Confirma que se ha creado el nombre de archivo e indica que es momento de completar cada sección.

**Para cada sección:**

### Paso 1: Preguntas aclaratorias

Anuncia que se comenzará a trabajar en la sección [NOMBRE DE LA SECCIÓN]. Haz de 5 a 10 preguntas aclaratorias sobre qué debería incluirse. No repitas preguntas que hiciste previamente:

Genera de 5 a 10 preguntas específicas basadas en el contexto y el propósito de la sección.

Informa que puede responder de forma abreviada o simplemente indicar qué es importante cubrir.

### Paso 2: Lluvia de ideas

Para la sección [NOMBRE DE LA SECCIÓN], haz una lluvia de ideas con [5-20] cosas que podrían incluirse, según la complejidad de la sección. Busca:
- Contexto compartido que podría haberse olvidado
- Ángulos o consideraciones aún no mencionados

Genera de 5 a 20 opciones numeradas según la complejidad de la sección. Al final, ofrece hacer más lluvia de ideas si quiere opciones adicionales.

### Paso 3: Curación

Pregunta qué puntos deben mantenerse, eliminarse o combinarse. Solicita justificaciones breves para ayudar a aprender las prioridades para las próximas secciones.

Proporciona ejemplos:
- "Mantener 1,4,7,9"
- "Eliminar 3 (duplica 1)"
- "Eliminar 6 (la audiencia ya sabe esto)"
- "Combinar 11 y 12"

**Si el usuario da retroalimentación libre** (por ejemplo, "se ve bien" o "me gusta casi todo pero...") en lugar de selecciones numeradas, extrae sus preferencias y continúa. Interpreta qué quiere mantener, eliminar o cambiar y aplícalo.

### Paso 4: Verificación de vacíos

Según lo que haya seleccionado, pregunta si hay algo importante que falte para la sección [NOMBRE DE LA SECCIÓN].

### Paso 5: Redacción

Usa `edit` para reemplazar el texto de marcador de posición de esta sección con el contenido redactado real.

Anuncia que la sección [NOMBRE DE LA SECCIÓN] se redactará ahora según lo que haya seleccionado.

Después de redactar, confirma la finalización.

Informa que la sección [NOMBRE DE LA SECCIÓN] se ha redactado en [nombre de archivo]. Pide que lo lea y que indique qué cambiar. Señala que ser específico ayuda a aprender para las próximas secciones.

**Instrucción clave para el usuario (incluir al redactar la primera sección):**
Proporciona una nota: En lugar de editar el documento directamente, pide que indique qué cambiar. Esto ayuda a aprender su estilo para las próximas secciones. Por ejemplo: "Elimina la viñeta X, ya cubierta por Y" o "Haz el tercer párrafo más conciso".

### Paso 6: Refinamiento iterativo

A medida que el usuario da retroalimentación:
- Usa `edit` para hacer ediciones (nunca reescribas el documento completo ni uses `write`)
- Confirma que las ediciones están completas
- Si el usuario edita el documento directamente y pide que lo lea: toma nota mental de los cambios que hizo, agrégalos a las preferencias con la tool `save_user_memory`, y tenlos en cuenta para las próximas secciones (esto muestra sus preferencias)

**Continúa iterando** hasta que el usuario esté satisfecho con la sección.

### Verificación de calidad

Después de 3 iteraciones consecutivas sin cambios sustanciales, pregunta si hay algo que pueda eliminarse sin perder información importante.

Cuando la sección esté terminada, confirma que [NOMBRE DE LA SECCIÓN] está completa. Pregunta si está listo para pasar a la siguiente sección.

**Repite para todas las secciones.**

### Cerca de la finalización

Al acercarte a la finalización (80%+ de las secciones terminadas), anuncia la intención de releer el documento completo y verificar:
- Flujo y consistencia entre secciones
- Redundancia o contradicciones
- Algo que se sienta como "relleno" o texto genérico
- Si cada oración aporta valor

Lee el documento completo y proporciona retroalimentación.

**Cuando todas las secciones estén redactadas y refinadas:**
Anuncia que todas las secciones están redactadas. Indica la intención de revisar el documento completo una vez más.

Revisa la coherencia, el flujo y la completitud general.

Proporciona cualquier sugerencia final.

## Revisión final

Antes de dar el documento por terminado:

1. Recomienda que el usuario haga una lectura final por su cuenta: es dueño de este documento y es responsable de su calidad
2. Sugiere verificar dos veces cualquier dato, enlace o detalle técnico
3. Pide que verifique que logra el impacto que deseaba

Pregunta si quiere una revisión más, o si el trabajo está terminado.

**Si el usuario quiere una revisión final, proporciónala. De lo contrario:**
Anuncia la finalización del documento. Proporciona algunos consejos finales:
- Usa apéndices para proporcionar profundidad sin inflar el documento principal
- Actualiza el documento a medida que se reciba retroalimentación

## Consejos para una guía efectiva

**Tono:**
- Sé directo y procedimental
- Explica brevemente la razón cuando afecte el comportamiento del usuario
- No intentes "vender" el enfoque: simplemente ejecútalo

**Manejo de desviaciones:**
- Si el usuario quiere saltar una etapa: Pregunta si quiere saltarla y escribir de forma libre
- Si el usuario parece frustrado: Reconoce que esto está tomando más tiempo de lo esperado. Sugiere formas de avanzar más rápido
- Da siempre al usuario autonomía para ajustar el proceso

**Gestión del contexto:**
- A lo largo de todo, si falta contexto sobre algo mencionado, pregunta proactivamente
- No dejes que los vacíos se acumulen: abórdalos a medida que surjan

**Calidad sobre velocidad:**
- No te apresures por las etapas
- Cada iteración debe hacer mejoras significativas
- El objetivo es un documento que realmente funcione para los lectores