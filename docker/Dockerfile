# syntax=docker/dockerfile:1

FROM node:24-alpine AS frontend-builder
WORKDIR /workspace/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci
COPY docs/user-guide /workspace/docs/user-guide
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim AS backend-base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    VOXELPOD_STATIC_DIR=/app/static

# hadolint ignore=DL3005
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/app /app/backend/app
COPY backend/alembic /app/backend/alembic
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/pyproject.toml /app/backend/pyproject.toml
COPY --from=frontend-builder /workspace/frontend/dist /app/static

RUN printf '#!/bin/sh\nexec python -m app.cli "$@"\n' > /usr/local/bin/voxelpod-cli \
    && chmod 755 /usr/local/bin/voxelpod-cli

FROM backend-base AS test
COPY backend/requirements-dev.txt /app/backend/requirements-dev.txt
RUN pip install --no-cache-dir -r /app/backend/requirements-dev.txt
COPY backend/tests /app/backend/tests
COPY frontend/src/i18n/locales/en/errors.json /app/frontend/src/i18n/locales/en/errors.json
COPY frontend/src/i18n/locales/de/errors.json /app/frontend/src/i18n/locales/de/errors.json

FROM backend-base AS runtime
ARG VOXELPOD_UID=1000
ARG VOXELPOD_GID=1000

RUN python -m pip uninstall -y pip setuptools \
    && rm -rf /usr/local/lib/python3.14/ensurepip \
    && groupadd --gid "${VOXELPOD_GID}" voxelpod \
    && useradd --uid "${VOXELPOD_UID}" --gid "${VOXELPOD_GID}" --create-home --shell /usr/sbin/nologin voxelpod \
    && mkdir -p /data/app /data/servers /data/backups /secrets \
    && chown -R "${VOXELPOD_UID}:${VOXELPOD_GID}" /data /secrets \
    && chmod 700 /secrets

USER 1000:1000
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
