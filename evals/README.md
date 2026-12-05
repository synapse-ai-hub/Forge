<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Synapse" width="150">
</p>

---

<h1 align="center">Evals de creadores</h1>

---

Evals locales para workflows, tools, skills y agentes. Los casos se pueden ejecutar manualmente o con el runner de navegador real.

## Estructura

Cada subcarpeta contiene:

- `dataset.csv`: 10 casos fijos —4 simples, 4 medios y 2 complejos— y una columna `session_id` que completás manualmente.
- `usage_cases.csv` (opcional): casos para probar el uso del artefacto creado, separados de los casos que evalúan al creador. Incluye `case_id`, `source_case_id`, `title`, `preconditions`, `user_request` y `expected_behavior`. `user_request` contiene solo la entrada natural del usuario final, sin instrucciones de usar el artefacto ni mencionar su tipo. Estos casos son manuales y no los procesan `evals-capture` ni `evals-judge`.
- `results.csv`: registros append-only de cada corrida, su estado, errores/avisos, traza completa y resultados de evaluación. Permite conservar corridas repetidas del mismo caso con distintos modelos del creador.

Columnas del dataset: `case_id`, `difficulty`, `title`, `preconditions`, `user_request`, `expected_behavior`, `session_id`. Cada expectativa especifica qué debe hacer el creador y qué debe evitar.

Cada fila de resultados guarda el `session_id`, estado/error/avisos de ejecución, provider/modelo del creador leído de DB, la traza, el provider/modelo de cada evaluador, el puntaje y desviaciones del LLM-juez, el puntaje del modelo de decisión y los campos manuales `human_evaluation` y `comments`.

## Ejecución automatizada en navegador

`evals/run_creator_evals.py` conduce las páginas reales `agent.html`, `skill.html`, `tool.html` y `workflow.html` con Playwright. Reutiliza la misma pestaña: entre casos del mismo creador pulsa **Nueva conversación**; al cambiar de tipo de creador, navega esa misma pestaña a su página. Envía los turnos desde los formularios y el chat de la interfaz, usando los `POST /api/create/<tipo>` reales y el streaming SSE real; no sustituye endpoints ni simula el comportamiento de la aplicación.

El formulario y el primer mensaje (`TURNO 1`) de **cada caso nuevo** se leen directamente del dataset; no generan una llamada a un modelo. Dentro de la conversación actual, después de **cada respuesta completa del creador**, el runner llama directamente a la API Gemini Decisions (`https://generativelanguage.googleapis.com/v1beta/decisions`) con una pregunta `noul`. El decisor y los clientes LLM de Google usan `GOOGLE_API_KEY`; el modelo de decisión se configura con `GEMINI_DECISION_MODEL` y por defecto es `gemini-decision-1`. Como en Gandi, se reintentan únicamente los HTTP 429: cinco intentos como máximo, backoff exponencial desde 2 segundos hasta 60, con jitter. Los demás errores, incluidos 503, fallan explícitamente sin usar Gemini como fallback. Solo una confianza de al menos 0.8 genera una llamada a Gemini para redactar una respuesta dentro de ese chat; si no alcanza el umbral, el caso termina sin llamar a Gemini. El simulador usa `google/gemini-3.5-flash-lite`, carga sus instrucciones desde `backend/agent/prompts/evals/simulate_creator_user.jinja` mediante `Agent.prompt` y no recibe `expected_behavior`. El runner y los jueces esperan 20 segundos entre llamadas nuevas a modelos; el backoff de reintentos es independiente.

Para usar el runner automatizado, instalá sus dependencias una vez. Chromium solo hace falta para ese runner; no lo instales si únicamente vas a capturar o evaluar sesiones existentes:

```powershell
pip install -r requirements.txt
python -m playwright install chromium
```

Ejecutá primero un caso individual:

```powershell
python -m evals.run_creator_evals --creator tools --case-id TOOL-S01
```

Para una corrida visible, agregá `--headed`. El destino predeterminado es `http://localhost:8080`; se puede cambiar con `--base-url`. El modelo del creador conserva el valor predeterminado/inherente de la aplicación, o se puede fijar con `--creator-provider` y `--creator-model`. El modelo de decisión se configura con `GEMINI_DECISION_MODEL` (predeterminado: `gemini-decision-1`) y requiere `GOOGLE_API_KEY`; Gemini 3.5 Flash Lite solo redacta los turnos que la decisión habilita.

Los timeouts predeterminados son 300 segundos por respuesta y 1800 segundos por caso; se pueden ajustar con `--turn-timeout-seconds` y `--case-timeout-seconds`. Cada corrida obtiene el `creator_id` de la solicitud real y guarda la traza desde SQLite sin editar `dataset.csv`. Los errores HTTP 413, 429/503 sin recuperar, errores del stream, timeouts y respuestas incompletas se registran como ejecución fallida; los reintentos recuperados quedan en `run_warnings`. Un 413 no se reintenta porque esperar no reduce el tamaño del contenido.

La ejecución usa la base de datos, archivos, recursos, credenciales y proveedores reales de la instancia configurada. Las llamadas a Gemini Decisions y al LLM de Google usan `GOOGLE_API_KEY` en el entorno o en `.env`; el runner carga `.env` al importar `Agent`. Puede crear o modificar artefactos y activar acciones definidas por un caso. Los adjuntos referenciados por un caso deben existir como fixtures locales; si falta uno, la corrida falla antes de enviar el caso.

Después de ejecutar los casos, evaluá las trazas con los jueces existentes:

```powershell
python -m evals.run_judges --creator tools
```

Usá `--creator all` o un nombre de creador (`agents`, `skills`, `tools`, `workflows`) para seleccionar otro alcance. Los casos de `usage_cases.csv` siguen siendo una etapa separada y todavía no los ejecuta este runner.

## Flujo manual

1. Elegí un caso y ejecutalo manualmente en la interfaz del creador con el modelo que quieras evaluar.
2. Copiá únicamente el ID de esa conversación de creador en la columna `session_id` de la fila correspondiente. El ID debe existir en `creators.creator_id`; no es un ID de la tabla `sessions`.
3. Desde la raíz del repositorio, capturá las sesiones:

   ```powershell
   python -m evals.capture_sessions                 # Los cuatro creadores
   python -m evals.capture_sessions --creator workflows
   python -m evals.capture_sessions --creator tools
   python -m evals.capture_sessions --creator skills
   python -m evals.capture_sessions --creator agents
   ```

   El comando consulta `creators` en modo de solo lectura y copia **todas** las filas del `creator_id`, en orden de inserción (`id`): todos los turnos, pasos, subpasos, mensajes, llamadas/resultados de tools y filas de resultado/llamada que existan. Conserva los valores de cada columna sin filtrar roles ni reconstruir la conversación. La traza queda en `results.csv` junto con los provider/modelos encontrados. Repetir la misma captura de `case_id` + `session_id` no duplica el registro; otra sesión para el mismo caso genera una corrida nueva.
4. Cuando estén capturadas las sesiones que querés evaluar, ejecutá los jueces:

   ```powershell
   python -m evals.run_judges                    # Los cuatro creadores
   python -m evals.run_judges --creator workflows
   python -m evals.run_judges --creator tools
   python -m evals.run_judges --creator skills
   python -m evals.run_judges --creator agents
   ```

   Cada corrida se evalúa individualmente con el caso de uso, el comportamiento esperado y la traza íntegra. El LLM-juez usa `google/gemini-3.5-flash-lite`, `temperature=0` y `top_p=0.5`. El segundo puntaje usa la API Gemini Decisions directa, con el modelo configurado por `GEMINI_DECISION_MODEL` (predeterminado `gemini-decision-1`) y la respuesta estructurada `score`; sus instrucciones y criterios se cargan desde un prompt Jinja. El score tipado 0–5 se divide por 5 al guardarse, para normalizarlo a escala 0–1. No espera ni procesa texto del modelo de decisión. Si un juez no está disponible o devuelve una salida inválida, el error queda explícito en su columna y la corrida no se marca como completa.
5. Completá manualmente `human_evaluation` y `comments` en la fila de `results.csv`. `human_evaluation` y `llm_judge_score` usan la escala 0–5; `decision_score` se guarda normalizado en escala 0–1.

Las corridas completas ya evaluadas se omiten al volver a ejecutar `evals-judge`; las incompletas se intentan de nuevo. Los valores humanos no se sobrescriben.

## Columnas de resultados

- `creator_provider`, `creator_model`: valores registrados en las filas de la sesión del creador.
- `run_status`, `run_error`, `run_warnings`: estado de la ejecución, error terminal y avisos recuperables.
- `judge_provider`, `judge_model`: provider/modelo fijo llamado directamente por Google GenAI.
- `llm_judge_score`: puntaje entero de 0 a 5.
- `llm_judge_deviations`: lista JSON con desviaciones concretas y referencias a filas/pasos de DB; `[]` significa que no se detectaron desviaciones.
- `decision_provider`, `decision_model`: proveedor Gemini y modelo configurado para la llamada directa a Decisions.
- `decision_score`: score tipado de 0–5 dividido por 5 y guardado en escala normalizada 0–1.
- `human_evaluation`, `comments`: evaluación y notas manuales.
- `llm_judge_error`, `decision_error`, `evaluation_status`: errores explícitos y estado de la corrida.

La traza se conserva íntegra para que el juez evalúe los pasos, no solo el último mensaje. Puede contener razonamiento registrado, contenido privado o datos sensibles: revisá `results.csv` antes de compartirlo o versionarlo.

## Implementación y referencias

La captura usa `sqlite3` de la biblioteca estándar y la DB de la aplicación. La evaluación usa `Agent.prompt` únicamente para renderizar prompts, llama directamente a Google GenAI para las respuestas y el juez LLM, y llama a Gemini Decisions con el endpoint HTTP directo usado por Gandi. La ejecución automatizada requiere Playwright Python y Chromium.

El formato sigue principios de ejemplos de referencia, evaluadores explícitos y revisión de trayectorias:

- [OpenAI Evals](https://platform.openai.com/docs/guides/evals)
- [LangSmith: Evaluation](https://docs.langchain.com/langsmith/evaluation)
- [LangSmith Cookbook: evaluación de pasos intermedios de agentes](https://github.com/langchain-ai/langsmith-cookbook/blob/main/testing-examples/agent_steps/evaluating_agents.ipynb)
- [Promptfoo: expected outputs](https://www.promptfoo.dev/docs/configuration/expected-outputs/)


