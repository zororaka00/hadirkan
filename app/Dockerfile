FROM node:22-alpine AS frontend
WORKDIR /build
COPY package*.json ./
RUN npm ci --ignore-scripts --no-fund --no-audit
COPY scripts/vendor.mjs scripts/
COPY styles.css ./
COPY src/templates/ src/templates/
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" HOST=0.0.0.0 PORT=8080 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache && useradd --uid 10001 --user-group --create-home hadirkan
COPY migrations/ migrations/
COPY scripts/ scripts/
COPY src/ src/
COPY --from=frontend /build/src/static/ src/static/
USER 10001
EXPOSE 8080
CMD ["python", "src/main.py", "--log-level", "WARNING"]
