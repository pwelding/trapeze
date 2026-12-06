# syntax=docker/dockerfile:1
FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
# openssl creates the local-only HTTPS certificate on first start (see docker/40-pdfstudio-cert.sh).
RUN apk add --no-cache openssl
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --chmod=0755 docker/40-pdfstudio-cert.sh /docker-entrypoint.d/40-pdfstudio-cert.sh
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 443
HEALTHCHECK --interval=10s --timeout=3s --retries=6 CMD wget -q --spider --no-check-certificate https://127.0.0.1/taskpane.html || exit 1
