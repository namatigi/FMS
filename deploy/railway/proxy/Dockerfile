# Public entry point for a Railway deployment: nginx in front of core-api, ingest-api, analytics
# and web, reached over Railway's private network. See deploy/railway/README.md.
# Build context: this folder (Railway "Root Directory" = deploy/railway/proxy).
FROM nginx:1.29-alpine

# Upstream addresses default to the Railway service names used in the guide; override any of them
# as service variables if the services are named differently.
ENV PORT=8080 \
    CORE_API_HOST=core-api.railway.internal CORE_API_PORT=8080 \
    INGEST_API_HOST=ingest-api.railway.internal INGEST_API_PORT=8081 \
    ANALYTICS_HOST=analytics.railway.internal ANALYTICS_PORT=8090 \
    WEB_HOST=web.railway.internal WEB_PORT=80 \
    NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    NGINX_ENVSUBST_FILTER="^(PORT|CORE_API_|INGEST_API_|ANALYTICS_|WEB_|NGINX_LOCAL_RESOLVERS)"

# The image's entrypoint sets NGINX_LOCAL_RESOLVERS from /etc/resolv.conf (Railway's DNS), then
# substitutes the variables above into this template as /etc/nginx/conf.d/default.conf.
COPY fms.conf.template /etc/nginx/templates/default.conf.template

HEALTHCHECK --interval=10s --timeout=3s CMD wget -q -O /dev/null "http://127.0.0.1:${PORT}/nginx-health" || exit 1
