#!/bin/sh
# Start one FMS cloud role: FMS_SERVICE=core | ingest | worker.
set -eu

case "${FMS_SERVICE:-core}" in
  core)
    if [ "${RUN_MIGRATIONS:-true}" != "false" ]; then
      python manage.py fms_core_migrate
    fi
    # First administrator of a new deployment (see fms_create_admin): does nothing once the user exists.
    # A mistake in the FMS_ADMIN_* variables (say, a short password) is logged but must not keep the
    # API from starting; a failed migration above still does.
    if [ -n "${FMS_ADMIN_EMAIL:-}" ]; then
      if ! python manage.py fms_create_admin --only-if-no-admin --email "$FMS_ADMIN_EMAIL" --name "${FMS_ADMIN_NAME:-Administrator}"; then
        echo "fms_create_admin failed (see above): starting without creating the administrator; fix FMS_ADMIN_* and restart" >&2
      fi
    fi
    # Staging/demo only: the demo stations and accounts (see fms_load_demo). Never set in production.
    if [ "${FMS_DEMO_DATA:-false}" = "true" ]; then
      if ! python manage.py fms_load_demo; then
        echo "fms_load_demo failed (see above): starting without the demo data; fix FMS_DEMO_* and restart" >&2
      fi
    fi
    # The API process never needs these: keep them out of its environment (/proc/<pid>/environ).
    unset FMS_ADMIN_PASSWORD FMS_DEMO_PASSWORD FMS_DEMO_GATEWAY_KEY FMS_DEMO_PTS_SECRET
    exec gunicorn fms_cloud.wsgi -c gunicorn.conf.py
    ;;
  ingest)
    exec gunicorn fms_cloud.wsgi -c gunicorn.conf.py
    ;;
  worker)
    exec python manage.py fms_worker
    ;;
  *)
    echo "FMS_SERVICE must be core, ingest or worker" >&2
    exit 64
    ;;
esac
