# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS frontend-build
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    BLI_ENV=production \
    BLI_FRONTEND_DIR=/app/frontend/dist
WORKDIR /app
RUN groupadd --gid 10001 bli && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin bli
# Render secret files are group-readable by GID 1000. Retain supplementary
# group membership by specifying only the user in USER below.
RUN getent group 1000 >/dev/null || groupadd --gid 1000 render-secrets
RUN usermod -a -G 1000 bli
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt && python -m pip check
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY --from=frontend-build /build/frontend/dist/ ./frontend/dist/
USER bli
EXPOSE 8000
# Local smoke default. Cloud proxy configuration is a separate deployment task.
CMD ["python", "-m", "uvicorn", "src.lead_intelligence.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers"]
