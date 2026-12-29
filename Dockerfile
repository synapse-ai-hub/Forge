# syntax=docker/dockerfile:1

# ==============================================================================
# Stage 1 — Build frontend (Vite + TypeScript)
# ==============================================================================
FROM node:20-alpine AS frontend-build

WORKDIR /app/frontend

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./
COPY docker/collect_licenses.py ./collect_licenses.py

ARG VITE_MODE=prod
ARG VITE_URL_DEV=
ARG VITE_URL_PROD=
ENV VITE_MODE=$VITE_MODE \
    VITE_URL_DEV=$VITE_URL_DEV \
    VITE_URL_PROD=$VITE_URL_PROD

RUN npm run build

# License bundle for the bundled frontend deps (only dist ships in the
# final image, so the collected texts/SBOM ride along separately).
RUN apk add --no-cache python3 \
    && python3 collect_licenses.py \
        --node-modules frontend=/app/frontend/node_modules \
        --out-dir /app/frontend/THIRD_PARTY_LICENSES \
        --sbom-out /app/frontend/sbom.cdx.json

# ==============================================================================
# Stage 1b — Build backend node dependencies (used by the agent skills)
# ==============================================================================
FROM node:20-alpine AS backend-node

WORKDIR /app/backend

COPY backend/package*.json ./
RUN npm install --omit=dev

# ==============================================================================
# Stage 2a — Backend base (shared code, config, no frontend yet)
# ==============================================================================
FROM python:3.12-slim AS backend-base

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       curl \
       nodejs \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./backend/

COPY --from=backend-node /app/backend/node_modules ./backend/node_modules

# License files carried by the distribution: project license, NOTICE,
# the committed third-party inventory, plus THIRD_PARTY_LICENSES/ and
# sbom.cdx.json generated below from the installed trees (site-packages
# of this interpreter + backend/node_modules), direct and transitive.
COPY LICENSE NOTICE THIRD_PARTY_NOTICES.md ./
COPY docker/collect_licenses.py ./collect_licenses.py
RUN python collect_licenses.py \
        --node-modules backend=/app/backend/node_modules \
        --out-dir /app/THIRD_PARTY_LICENSES \
        --sbom-out /app/sbom.cdx.json

# Copy local ~/.config/synapseForge into /root/.config/synapseForge during build
RUN mkdir -p /root/.config/synapseForge
COPY --from=user_config ./ /root/.config/synapseForge/

EXPOSE 8080

# ==============================================================================
# Stage 2b — Backend only (for ACI / separated deployments)
# ==============================================================================
FROM backend-base AS backend-only

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]

# ==============================================================================
# Stage 2c — Backend only with a database snapshot (-db support)
# ==============================================================================
FROM backend-base AS backend-only-with-db

COPY --from=agent_db agent.db ./backend/agent/agent_db/agent.db

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]

# ==============================================================================
# Stage 2d — Autocontained (backend + frontend static files)
# ==============================================================================
FROM backend-base AS autocontained

COPY --from=frontend-build /app/frontend/dist/ ./frontend/dist/

# Merge the frontend license bundle collected in the build stage into
# this image's THIRD_PARTY_LICENSES/ and sbom.cdx.json.
COPY --from=frontend-build /app/frontend/THIRD_PARTY_LICENSES/ ./THIRD_PARTY_LICENSES/
COPY --from=frontend-build /app/frontend/sbom.cdx.json /tmp/sbom-frontend.cdx.json
RUN python collect_licenses.py --merge-sbom /app/sbom.cdx.json /tmp/sbom-frontend.cdx.json \
    && rm /tmp/sbom-frontend.cdx.json

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8080"]
