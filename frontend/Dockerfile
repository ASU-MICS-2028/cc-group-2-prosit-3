# Production web app: Vite builds static files, Caddy serves them over HTTPS and forwards
# /api to the FastAPI service and /mqtt (WebSocket) to the broker, all on ports 80/443.
# Build from the repository root:  docker build -f frontend/Dockerfile .
# The live view connects to /mqtt on the page's own address (set VITE_MQTT_WS to override).
FROM node:22-alpine AS build
WORKDIR /app
COPY shared shared
COPY frontend/package.json frontend/package-lock.json frontend/
RUN cd frontend && npm ci --no-audit --no-fund
COPY frontend frontend
ARG VITE_MQTT_WS
ENV VITE_MQTT_WS=$VITE_MQTT_WS
RUN cd frontend && npx vite build

FROM caddy:2-alpine
COPY --from=build /app/frontend/dist /srv
COPY infra/aws/Caddyfile /etc/caddy/Caddyfile
