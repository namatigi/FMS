#!/usr/bin/env bash
# Run the checks of .github/workflows/ci.yml on this machine (Linux, macOS, or Git Bash on Windows).
#
#   scripts/ci-local.sh              every job
#   scripts/ci-local.sh cloud web    only these jobs
#   make ci [JOBS="cloud web"]       the same through make
#
# Jobs: shared node edge cloud analytics web mobile deploy images
# Optional (not in the default run): scan  -  Trivy on the images built by `images`, as CI does:
#   fails on a fixable CRITICAL, lists fixable HIGH. Runs Trivy from its Docker image (first run
#   downloads it and its vulnerability database).
#
# Postgres: the database suites create and drop their own throwaway databases (fms_ci_*), so a
# server you can create databases on is enough. By default the compose pg-primary on port 15432
# (`make up` with PG_PORT=15432). Point elsewhere with:
#   CI_PG_ADMIN_URL=postgres://user:pass@host:port/postgres
# Databases are created/dropped with a local `psql`, or else with psql inside the Postgres
# container (CI_PG_CONTAINER, default fms-pg-primary-1).
# Set CI_INSTALL=1 to run `npm ci` / `pip install` first, as CI does (slow; off by default).
# Not covered: image push/signing (needs registry credentials).
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
ADMIN_URL="${CI_PG_ADMIN_URL:-postgres://fms:fms-dev-password@localhost:15432/postgres}"
BASE_URL="${ADMIN_URL%/*}"              # postgres://user:pass@host:port
ALL_JOBS="shared node edge cloud analytics web mobile deploy images"
JOBS="${*:-$ALL_JOBS}"
LOG_DIR="${CI_LOG_DIR:-$ROOT/.ci-local}"
mkdir -p "$LOG_DIR"

declare -a RESULTS=()
FAILED=0

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

# run <job> <description> <command...>: run in a subshell, log to $LOG_DIR/<job>.log, record the result
run() {
  local job="$1" what="$2"; shift 2
  local log="$LOG_DIR/$job.log"
  say "$job: $what"
  local start=$SECONDS
  if ( "$@" ) >"$log" 2>&1; then
    RESULTS+=("PASS  $job  ($((SECONDS - start)) s)  $what")
  else
    RESULTS+=("FAIL  $job  ($((SECONDS - start)) s)  $what   -> $log")
    FAILED=1
    tail -n 25 "$log"
  fi
}

# Python of a service: its .venv when present (Windows or POSIX layout), else python3/python.
# Absolute, so it still works after a `cd` into the service.
pyfor() {
  local dir; dir="$(cd "$1" && pwd)"
  for p in "$dir/.venv/Scripts/python.exe" "$dir/.venv/bin/python"; do
    [ -x "$p" ] && { echo "$p"; return; }
  done
  command -v python3 || command -v python
}

npm_install() { if [ "${CI_INSTALL:-0}" = "1" ]; then if [ -f package-lock.json ]; then npm ci; else npm install; fi; fi; }

psql_admin() {
  # Uses the server's own psql when it runs in the compose pg-primary container, else a local psql.
  if command -v psql >/dev/null 2>&1; then
    psql "$ADMIN_URL" -v ON_ERROR_STOP=1 -qc "$1"
  else
    docker exec "${CI_PG_CONTAINER:-fms-pg-primary-1}" sh -c "psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -qc \"$1\""
  fi
}

# ------------------------------------------------------------------ jobs (one function each, as in ci.yml)

job_shared() {
  cd packages/shared && npm_install && npm run typecheck --if-present && npm test --if-present && npm run build --if-present
}

job_node() {
  # packages/zra-client, packages/fiscal-printer, tools/pts-simulator (edge-gateway has its own job: needs Postgres)
  for p in packages/zra-client packages/fiscal-printer tools/pts-simulator; do
    echo "--- $p"
    (cd "$p" && npm_install && npm run typecheck --if-present && npm run lint --if-present &&
      npm test --if-present && npm run build --if-present) || return 1
  done
}

job_edge() {
  (cd packages/shared && npm run build --if-present) || return 1
  for p in packages/zra-client packages/fiscal-printer; do (cd "$p" && npm run build --if-present) || return 1; done
  cd services/edge-gateway && npm_install &&
    npm run typecheck --if-present && npm run lint --if-present &&
    # the test helpers create and reset this database themselves (src/test/helpers.ts: fms_edge_test)
    TEST_PG_ADMIN_URL="$ADMIN_URL" TEST_DATABASE_URL="$BASE_URL/fms_edge_test" npm test --if-present &&
    npm run build --if-present
}

job_cloud() {
  cd services/cloud
  local py; py="$(pyfor .)"
  [ "${CI_INSTALL:-0}" = "1" ] && "$py" -m pip install -q -r requirements-dev.txt
  "$py" -m ruff check fms_cloud tests &&
    "$py" -m ruff format --check fms_cloud tests &&
    TEST_PG_ADMIN_URL="$ADMIN_URL" TEST_DB_NAME=fms_ci_cloud "$py" -m pytest -q
  local rc=$?
  for db in fms_ci_cloud fms_ci_cloud_tpl; do psql_admin "DROP DATABASE IF EXISTS $db WITH (FORCE)" || true; done
  return $rc
}

job_analytics() {
  local url="$BASE_URL/fms_ci_analytics"
  psql_admin "DROP DATABASE IF EXISTS fms_ci_analytics WITH (FORCE)" &&
    psql_admin "CREATE DATABASE fms_ci_analytics" || return 1
  DATABASE_URL="$url" node db/migrate.mjs --seed || return 1
  local py; py="$(pyfor services/analytics)"
  [ "${CI_INSTALL:-0}" = "1" ] && (cd services/analytics && "$py" -m pip install -q -r requirements-dev.txt)
  (cd services/analytics && TEST_DATABASE_URL="$url" DATABASE_URL="$url" DATABASE_URL_RO="$url" \
    JWT_SECRET=ci-only-jwt-secret-0123456789abcdef "$py" -m pytest -q -p no:warnings)
  local rc=$?
  psql_admin "DROP DATABASE IF EXISTS fms_ci_analytics WITH (FORCE)" || true
  return $rc
}

job_web() {
  (cd packages/shared && npm run build --if-present) || return 1
  cd apps/web && npm_install && npm run typecheck --if-present && npm run lint --if-present &&
    npm test --if-present && npm run build
}

job_mobile() {
  cd apps/mobile && npm_install && npm run typecheck && npm run lint --if-present && npm test --if-present -- --forceExit
}

job_deploy() {
  local py; py="$(pyfor services/analytics)"
  "$py" - <<'EOF' || return 1
import glob, sys
import yaml
files = glob.glob("deploy/**/*.y*ml", recursive=True) + glob.glob(".github/workflows/*.yml")
bad = 0
for f in files:
    try:
        list(yaml.safe_load_all(open(f, encoding="utf-8")))
    except Exception as e:
        bad += 1
        print(f"{f}: {e}")
print(f"{len(files)} YAML files, {bad} errors")
sys.exit(1 if bad else 0)
EOF
  docker compose -f deploy/docker-compose.yml --profile edge --profile observability config -q || return 1
  if command -v kubectl >/dev/null 2>&1; then
    for o in deploy/k8s/overlays/staging deploy/k8s/overlays/production deploy/k8s/dr; do
      echo "--- kustomize $o"; kubectl kustomize "$o" >/dev/null || return 1
    done
  else
    echo "kubectl not installed: kustomize builds skipped"
  fi
}

# Longest one image build may take (s). A stalled package download or a dropped connection to the
# Docker engine otherwise hangs the job with no output.
CI_IMAGE_TIMEOUT="${CI_IMAGE_TIMEOUT:-1200}"

job_images() {
  # Builds each image of the ci.yml matrix (no push, no Trivy scan). Full build output per image goes
  # to $LOG_DIR/image-<name>.log, so a slow or stuck step shows there while it runs.
  local spec name ctx file log start rc
  for spec in cloud:services/cloud:services/cloud/Dockerfile edge-gateway:.:services/edge-gateway/Dockerfile \
              analytics:services/analytics:services/analytics/Dockerfile web:apps/web:apps/web/Dockerfile \
              migrate:.:deploy/migrate/Dockerfile pts-simulator:.:deploy/pts-simulator/Dockerfile; do
    IFS=: read -r name ctx file <<<"$spec"
    log="$LOG_DIR/image-$name.log"
    start=$SECONDS
    rc=0
    timeout "$CI_IMAGE_TIMEOUT" docker build --progress=plain -f "$file" -t "fms-ci/$name:local" "$ctx" >"$log" 2>&1 || rc=$?
    if [ "$rc" -eq 0 ]; then
      echo "--- image $name: built in $((SECONDS - start)) s"
    else
      if [ "$rc" -eq 124 ]; then echo "--- image $name: timed out after $CI_IMAGE_TIMEOUT s"; else echo "--- image $name: failed"; fi
      tail -n 20 "$log"
      return 1
    fi
  done
}

job_scan() {
  # Same Trivy release as CI's aquasecurity/trivy-action@0.28.0.
  local trivy=(docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v fms-trivy-cache:/root/.cache
    aquasec/trivy:0.56.2 image --quiet --ignore-unfixed)
  local name rc=0
  for name in cloud edge-gateway analytics web migrate pts-simulator; do
    echo "--- scan $name"
    MSYS_NO_PATHCONV=1 "${trivy[@]}" --severity HIGH --format table "fms-ci/$name:local" || rc=1
    MSYS_NO_PATHCONV=1 "${trivy[@]}" --severity CRITICAL --exit-code 1 --format table "fms-ci/$name:local" || rc=1
  done
  return $rc
}

# ------------------------------------------------------------------ run

for j in $JOBS; do
  case "$j" in
    shared) run shared "packages/shared: typecheck, test, build" job_shared ;;
    node) run node "zra-client, fiscal-printer, pts-simulator: typecheck, lint, test, build" job_node ;;
    edge) run edge "services/edge-gateway: typecheck, lint, test (Postgres), build" job_edge ;;
    cloud) run cloud "services/cloud: ruff check + format, pytest (Postgres)" job_cloud ;;
    analytics) run analytics "services/analytics: migrate + seed, pytest (Postgres)" job_analytics ;;
    web) run web "apps/web: typecheck, lint, test, build" job_web ;;
    mobile) run mobile "apps/mobile: typecheck, lint, test" job_mobile ;;
    deploy) run deploy "deploy configs: YAML, compose config, kustomize" job_deploy ;;
    images) run images "docker build of the 6 CI images" job_images ;;
    scan) run scan "Trivy: no fixable CRITICAL in the 6 images (run images first)" job_scan ;;
    *) echo "unknown job '$j' (jobs: $ALL_JOBS scan)"; exit 2 ;;
  esac
done

say "summary (logs in $LOG_DIR)"
printf '%s\n' "${RESULTS[@]}"
exit $FAILED
