# OpenFlow AI web image: Vite production build served by Nginx (Phase 10, D44).
# Build from the repository root so the Nginx gateway config is in the context:
#   docker build -f frontend/Dockerfile -t openflow-web .
FROM node:22-alpine AS build

WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine

RUN mkdir -p /etc/nginx/snippets \
    && rm -f /etc/nginx/conf.d/default.conf
COPY infra/nginx/openflow.conf /etc/nginx/conf.d/default.conf
COPY infra/nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /web/dist /usr/share/nginx/html

EXPOSE 80 443

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
