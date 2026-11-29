<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Synapse" width="150">
</p>

---

<h1 align="center">Evals manuales de creadores</h1>

---

Evals locales para workflows, tools, skills y agentes. Los creadores y sus casos se ejecutan manualmente; los comandos de esta carpeta **no ejecutan creadores ni casos**.

## Estructura

Cada subcarpeta contiene:

- `dataset.csv`: 10 casos fijos —4 simples, 4 medios y 2 complejos— y una columna `session_id` que completás manualmente.
- `usage_cases.csv` (opcional): casos para probar el uso del artefacto creado, separados de los casos que evalúan al creador. Incluye `case_id`, `source_case_id`, `title`, `preconditions`, `user_request` y `expected_behavior`. `user_request` contiene solo la entrada natural del usuario final, sin instrucciones de usar el artefacto ni mencionar su tipo. Estos casos son manuales y no los procesan `evals-capture` ni `evals-judge`.
- `results.csv`: registros append-only de cada sesión capturada, su traza completa y los resultados de evaluación. Permite conservar corridas repetidas del mismo caso con distintos modelos del creador.

Columnas del dataset: `case_id`, `difficulty`, `title`, `preconditions`, `user_request`, `expected_behavior`, `session_id`. Cada expectativa especifica qué debe hacer el creador y qué debe evitar.

Cada fila de resultados guarda el `session_id`, el provider/modelo del creador leído de DB, la traza, el provider/modelo de cada evaluador, el puntaje y desviaciones del LLM-juez, el puntaje del modelo de decisión y los campos manuales `human_evaluation` y `comments`.

## Flujo manual

1. Elegí un caso y ejecutalo manualmente en la interfaz del creador con el modelo que quieras evaluar.
2. Copiá únicamente el ID de esa conversación de creador en la columna `session_id` de la fila correspondiente. El ID debe existir en `creators.creator_id`; no es un ID de la tabla `sessions`.
3. Desde la raíz del repositorio, capturá las sesiones:

   ```powershell
   evals-capture                 # Los cuatro creadores
   evals-capture workflows       # Solo workflows
   evals-capture tools           # Solo tools
   evals-capture skills          # Solo skills
   evals-capture agents          # Solo agentes
   ```

   El comando consulta `creators` en modo de solo lectura y copia **todas** las filas del `creator_id`, en orden de inserción (`id`): todos los turnos, pasos, subpasos, mensajes, llamadas/resultados de tools y filas de resultado/llamada que existan. Conserva los valores de cada columna sin filtrar roles ni reconstruir la conversación. La traza queda en `results.csv` junto con los provider/modelos encontrados. Repetir la misma captura de `case_id` + `session_id` no duplica el registro; otra sesión para el mismo caso genera una corrida nueva.
4. Cuando estén capturadas las sesiones que querés evaluar, ejecutá los jueces:

   ```powershell
   evals-judge                    # Los cuatro creadores
   evals-judge workflows          # Solo workflows
   evals-judge tools              # Solo tools
   evals-judge skills             # Solo skills
   evals-judge agents             # Solo agentes
   ```

   Cada corrida se evalúa individualmente con el caso de uso, el comportamiento esperado y la traza íntegra. El LLM-juez usa `google/gemini-3.5-flash-lite`, `temperature=0` y `top_p=0.5`. El segundo puntaje usa `Agent.decision` con `google/decision-1` y la respuesta estructurada `score`; sus instrucciones y criterios se cargan desde un prompt Jinja. El score tipado 0–5 se divide por 5 al guardarse, para normalizarlo a escala 0–1. No espera ni procesa texto del modelo de decisión y no se fija `max_tokens`. Si un juez no está disponible o devuelve una salida inválida, el error queda explícito en su columna y la corrida no se marca como completa.
5. Completá manualmente `human_evaluation` y `comments` en la fila de `results.csv`. `human_evaluation` y `llm_judge_score` usan la escala 0–5; `decision_score` se guarda normalizado en escala 0–1.

Las corridas completas ya evaluadas se omiten al volver a ejecutar `evals-judge`; las incompletas se intentan de nuevo. Los valores humanos no se sobrescriben.

## Columnas de resultados

- `creator_provider`, `creator_model`: valores registrados en las filas de la sesión del creador.
- `judge_provider`, `judge_model`: provider/modelo fijo usado por `Agent.llm_process`.
- `llm_judge_score`: puntaje entero de 0 a 5.
- `llm_judge_deviations`: lista JSON con desviaciones concretas y referencias a filas/pasos de DB; `[]` significa que no se detectaron desviaciones.
- `decision_provider`, `decision_model`: provider/modelo de `Agent.decision`.
- `decision_score`: score tipado de 0–5 dividido por 5 y guardado en escala normalizada 0–1.
- `human_evaluation`, `comments`: evaluación y notas manuales.
- `llm_judge_error`, `decision_error`, `evaluation_status`: errores explícitos y estado de la corrida.

La traza se conserva íntegra para que el juez evalúe los pasos, no solo el último mensaje. Puede contener razonamiento registrado, contenido privado o datos sensibles: revisá `results.csv` antes de compartirlo o versionarlo.

## Implementación y referencias

No se agregan dependencias. La captura usa `sqlite3` de la biblioteca estándar y la DB de la aplicación; la evaluación reutiliza `Agent.llm_process`, `Agent.decision` y el cargador Jinja existentes.

El formato sigue principios de ejemplos de referencia, evaluadores explícitos y revisión de trayectorias:

- [OpenAI Evals](https://platform.openai.com/docs/guides/evals)
- [LangSmith: Evaluation](https://docs.langchain.com/langsmith/evaluation)
- [LangSmith Cookbook: evaluación de pasos intermedios de agentes](https://github.com/langchain-ai/langsmith-cookbook/blob/main/testing-examples/agent_steps/evaluating_agents.ipynb)
- [Promptfoo: expected outputs](https://www.promptfoo.dev/docs/configuration/expected-outputs/)


