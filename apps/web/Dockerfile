# syntax=docker/dockerfile:1
# Build context: apps/web
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG VITE_USE_MOCKS=false
ENV VITE_USE_MOCKS=$VITE_USE_MOCKS
RUN npm run build

FROM nginx:1.29-alpine
# Mainline nginx: 1.27's Alpine (3.21) has no fixed libxml2, and 1.28's nginx.org package lags
# Alpine's security patches; 1.29 scans clean. Then security fixes for the base OS packages.
RUN apk upgrade --no-cache
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1
