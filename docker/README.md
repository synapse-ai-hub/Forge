<p align="center">
  <img src="https://github.com/synapse-ai-hub/sources/raw/main/logo_transparente.png" alt="Synapse" width="150">
</p>

---

<h1 align="center">Docker — synapseForge</h1>

---

## Origen de artefactos

Los artefactos generados en dev (`agents/`, `skills/`, `tools/`, `workflows/`, `knowledge/`, `mcp.json`, `config.json`) residen en el host en `~/.config/synapseForge/`.

Verificación previa al build:

```powershell
dir $env:USERPROFILE\.config\synapseForge
```

El directorio debe contener los artefactos a preservar. Todo lo que no esté en esa ruta no se incluye en la imagen.

## Inclusión en la imagen

Durante el build, el contenido de `~/.config/synapseForge/` se copia en `/root/.config/synapseForge/` dentro de la imagen:

```dockerfile
COPY --from=user_config ./ /root/.config/synapseForge/
```

El contexto `user_config` se define en `docker-compose.yml` mediante `additional_contexts` con la variable `SYNAPSEFORGE_USER_CONFIG_CONTEXT`.

## Procedimiento de guardado

Script `docker/docker-up.ps1`:

```powershell
.\docker\docker-up.ps1
.\docker\docker-up.ps1 -db
```

El script asigna `SYNAPSEFORGE_USER_CONFIG_CONTEXT` a `$env:USERPROFILE\.config\synapseForge` y ejecuta `docker compose build backend` + `docker compose up -d backend`. La opción `-db` incluye un snapshot consistente de `backend/agent/agent_db/agent.db`.

Para actualizar los artefactos preservados, repetir el procedimiento: modificar en dev, verificar `~/.config/synapseForge/` y ejecutar un nuevo build. La recreación del contenedor a partir de la misma imagen conserva los artefactos incluidos en el build. No existe volumen montado sobre `/root/.config/synapseForge/`.

## Ruta en runtime

`backend/agent/utils/config_dir.py:get_config_dir()` resuelve a `/root/.config/synapseForge` (HOME=`/root` dentro del contenedor).

## Targets

| Target | Descripción |
|---|---|
| `app` | Autocontenido. Compila `frontend/dist/` y lo sirve desde el backend. Puerto `8080`. |
| `backend` | Solo backend (`uvicorn backend.main:app`). Puerto `8080`. |
| `backend-only-with-db` | Variante utilizada por `docker-up.ps1 -db`. Incluye snapshot de `agent.db`. |

## Contenido del directorio

| Archivo | Descripción |
|---|---|
| `docker-up.ps1` | Define contextos de build y levanta el servicio `backend`. |
| `snapshot_agent_db.py` | Genera copia consistente de `agent.db` para el contexto `agent_db`. |
| `README.md` | Presente documento. |
