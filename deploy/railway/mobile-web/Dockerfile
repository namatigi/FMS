# The mobile app (apps/mobile, Expo) built for the web, pointing at the staging API: the same screens
# as the phone app, usable from any phone's or computer's browser. See deploy/railway/README.md.
# Build context: repo root (Railway Root Directory "/", RAILWAY_DOCKERFILE_PATH=deploy/railway/mobile-web/Dockerfile);
# Dockerfile.dockerignore next to this file keeps the context to apps/mobile.
FROM node:20-alpine AS build
WORKDIR /app
COPY apps/mobile/package.json apps/mobile/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/mobile ./
# Railway passes service variables to the build as build args. EXPO_PUBLIC_* are inlined at build time:
# set EXPO_PUBLIC_API_URL to the staging proxy (analytics is served by the same proxy).
ARG EXPO_PUBLIC_API_URL
ARG EXPO_PUBLIC_ANALYTICS_URL=
# preview = the staging variant (same as the EAS preview APK): app name "FMS Zambia (Preview)"
ARG APP_VARIANT=preview
ENV EXPO_PUBLIC_API_URL=${EXPO_PUBLIC_API_URL} EXPO_PUBLIC_ANALYTICS_URL=${EXPO_PUBLIC_ANALYTICS_URL} APP_VARIANT=${APP_VARIANT}
RUN test -n "$EXPO_PUBLIC_API_URL" || (echo "set EXPO_PUBLIC_API_URL to the staging proxy" >&2; exit 1)
# .env.local points at localhost for development: never let it into this build
RUN rm -f .env.local && npx expo export --platform web --output-dir dist

FROM nginx:1.29-alpine
COPY deploy/railway/mobile-web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
