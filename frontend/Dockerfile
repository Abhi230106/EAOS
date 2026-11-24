# EAOS dashboard image. Build from the repository root:  docker build -f frontend/Dockerfile .
# Stage 1 builds the static bundle (type-check + Vite); stage 2 serves it with nginx, which also
# proxies /api (REST + WebSocket) and /health to the API container, so the browser stays same-origin.
FROM node:22.21.1-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.28-alpine
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=10s --timeout=3s --retries=5 CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
