# Pendientes de modificación — activación de tools cargadoras

Fecha: 2026-12-18

## Principio general

Las tools cargadoras (`skill`, `reference`, `rag`, `task`, `template`) se activan **solo si tienen artefactos relacionados**: selección en UI o permisos en el YAML del agente. Nunca por defecto. Ninguna es visible para el usuario ni se tilde a mano en Tools: su activación deriva siempre de su propia selección/permisos.

Aplica a: UI (router y subagentes) y frontmatter (subagentes).

## Reglas por tool

### `skill` + `reference` (siempre juntas)

- Se activan solo si hay skills: elegidas en UI o declaradas en el YAML.
- Sin skills, ninguna de las dos. La tool `skill` sin skills no sirve para nada: con `skill_permissions` vacío rige deny-by-default y toda carga se rechaza (`backend/agent/tools/skill.py:36-55`).
- Ambas ocultas en la UI (`_HIDDEN_FROM_UI`, `backend/agent/utils/agent_helpers.py:35-36`).

Desvíos actuales:

- Router: piso siempre activo (`backend/agent/loop/helpers.py:242-245`), haya o no skills seleccionadas.
- Agente directo con selección UI: se activa `skill` pero no `reference` (`backend/agent/utils/chat_helpers.py:140-141`).
- Agente directo por frontmatter: no se activa ninguna; solo `template` se auto-activa (`chat_helpers.py:116-117`).
- Subagente vía `task`: no se activa ninguna; solo `template` (`backend/agent/tools/task.py:126-127`).

### `rag`

- Se activa solo si hay colecciones: elegidas en UI o en el YAML (`permission.rag`).
- Sin colecciones seleccionadas, no se activa.

Desvíos actuales:

- Router: piso `_ROUTER_RAG_FLOOR` siempre legible (`helpers.py:19,237-239`): colecciones internas `help` y `agent_conversations`.

### `task`

- Se activa solo si hay agentes: elegidos en UI o en el YAML (`permission.tasks`).

Desvío actual:

- Router sin permisos guardados: piso con `task` activo (`helpers.py:211-216`).

### `template`

- Se activa solo si hay templates: elegidos en UI o en el YAML.

Desvíos actuales:

- Router: piso siempre activo (`helpers.py:249`), haya o no templates.
- Frontmatter y vía `task`: auto-activación correcta cuando hay templates (`chat_helpers.py:116-117`, `task.py:126-127`).

## Colecciones internas y memoria

- `agent_conversations`: tool separada `search_memory`, que consulta la colección directo (`backend/agent/tools/search_memory.py:19-20,73-78`). Está en `ALWAYS_AVAILABLE_TOOLS` (`backend/agent/permissions.py:55`): siempre presente para cualquier agente, router incluido, oculta en la UI. **No depende de la tool `rag`.** Correcto, no tocar.
- `help`: **no tiene tool separada**. Solo se llega vía la tool `rag`, y hoy solo el router la tiene por el piso `_ROUTER_RAG_FLOOR`. Diseño esperado: tool separada, nunca visible, piso de router y de todos los agentes, sin depender de `rag`. Pendiente de corrección.
- `search_memory` / `save_user_memory`: siempre disponibles y ocultas para todos los agentes. Correcto, no tocar.

## Correcciones pendientes (resumen)

1. `skill` + `reference`: activar juntas solo con skills (UI o YAML), en router, agente directo y subagente vía `task`. Sacarlas del piso del router.
2. `template`: activar solo con templates (UI o YAML). Sacarla del piso del router.
3. `rag`: activar solo con colecciones (UI o YAML). Revisar el piso `_ROUTER_RAG_FLOOR` del router.
4. `help`: crear tool separada, oculta y siempre disponible para todos los agentes (como `search_memory`), sin depender de `rag`.
5. `task`: activar solo con agentes (UI o YAML); revisar el piso del router sin permisos.
