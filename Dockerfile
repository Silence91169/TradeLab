# TradeLab public demo: made-up demo prices only, never a token, nothing shared is saved.
# Build:  docker build -t tradelab-demo .
# Run:    docker run --rm -p 10000:10000 -e TRUSTED_PROXY_HOPS=0 tradelab-demo   ->  http://localhost:10000
# See DEPLOY.md for Render.

# 1. Build the dashboard
FROM node:22-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src ./src
RUN npm run build

# 2. The server
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PUBLIC_DEMO=1 \
    DATA_PROVIDER=demo \
    TRUSTED_PROXY_HOPS=1 \
    PORT=10000
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app backend/app
COPY --from=web /src/frontend/dist frontend/dist
# run as a normal user, not root; the database is a fresh temporary file on every start
RUN useradd --create-home --uid 10001 tradelab
USER tradelab
WORKDIR /app/backend
EXPOSE 10000
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-10000}\" --no-server-header"]
