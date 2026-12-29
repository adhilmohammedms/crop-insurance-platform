# Builds both portals and serves them with Caddy. Build context: the project folder.
FROM node:24-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM caddy:2-alpine
COPY gateway/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
RUN caddy validate --config /etc/caddy/Caddyfile
EXPOSE 80 8081
HEALTHCHECK --interval=10s --timeout=4s --retries=10 CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
