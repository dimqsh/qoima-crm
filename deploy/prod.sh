#!/usr/bin/env bash
# Production control for qoima-crm, wired to the one-click project scripts in T3 Code.
#
#   deploy/prod.sh restart            restart backend, frontend and nginx
#   deploy/prod.sh deploy             ship the last commit on main and rebuild the containers
#   deploy/prod.sh deploy --dry-run   list what deploy would change on the server, change nothing
#   deploy/prod.sh status             containers and site health
#
# Connects with the SSH key ~/.ssh/qoima_prod and repeats the steps of
# .github/workflows/deploy.yml, so it works without GitHub Actions.
set -euo pipefail

HOST="${QOIMA_HOST:-ubuntu@185.22.67.18}"
DEPLOY_PATH="${QOIMA_DEPLOY_PATH:-/home/ubuntu/projects/qoima-crm}"
SSH_KEY="${QOIMA_SSH_KEY:-$HOME/.ssh/qoima_prod}"
SITE_URL="${QOIMA_SITE_URL:-https://crm.si-automation.kz}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

SSH_OPTS=(
  -i "$SSH_KEY"
  -o IdentitiesOnly=yes
  -o BatchMode=yes
  -o ConnectTimeout=15
  -o ServerAliveInterval=30
  -o ServerAliveCountMax=20
  -o StrictHostKeyChecking=yes
)

log() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# Runs the bash script from stdin on the server inside DEPLOY_PATH.
# Remote positional args: $1 is DEPLOY_PATH, then the arguments given here.
# The script runs detached on the server and this side only follows its log,
# so a closed terminal or a lost connection cannot stop a deploy halfway.
# A server-side lock keeps two restarts or deploys from overlapping.
on_server() {
  local id
  id="qoima-prod-$(date +%Y%m%d-%H%M%S)-$$"
  {
    cat <<'PROLOGUE'
set -euo pipefail
cd "$1"
test -f .env || { echo "Missing $1/.env on the server" >&2; exit 1; }
exec 9>/tmp/qoima-prod.lock
flock -n 9 || { echo "Another restart or deploy is already running on the server" >&2; exit 1; }
find /tmp -maxdepth 1 \( -name 'qoima-deploy-*' -mmin +60 -o -name 'qoima-prod-*' -mtime +7 \) \
  -exec rm -rf {} + 2>/dev/null || true
PROLOGUE
    cat
  } | ssh "${SSH_OPTS[@]}" "$HOST" "cat > /tmp/$id.sh"

  ssh "${SSH_OPTS[@]}" "$HOST" bash -s -- "$id" "$DEPLOY_PATH" "$@" <<'RUNNER' ||
id="$1"
shift
: >"/tmp/$id.log"
setsid -w nohup bash "/tmp/$id.sh" "$@" >>"/tmp/$id.log" 2>&1 </dev/null &
pid=$!
tail -n +1 -f --pid="$pid" "/tmp/$id.log"
wait "$pid" && rc=0 || rc=$?
rm -f "/tmp/$id.sh"
exit "$rc"
RUNNER
    die "The server step failed or the connection dropped. If it dropped, the step keeps running on the server; its log is /tmp/$id.log there."
}

probe() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$SITE_URL$1" 2>/dev/null || true; }

# Polls the public site until the frontend, the API and the admin answer as expected.
wait_healthy() {
  local limit="$1" start=$SECONDS home api admin
  log "Checking $SITE_URL"
  while :; do
    home=$(probe /)
    api=$(probe /api/users/profile/)
    admin=$(probe /admin/login/)
    if [[ $home == 200 && $api == 401 && $admin == 200 ]]; then
      printf 'Site is up (%ss): / %s, /api/users/profile/ %s, /admin/login/ %s\n' \
        "$((SECONDS - start))" "$home" "$api" "$admin"
      return 0
    fi
    if ((SECONDS - start >= limit)); then
      die "Site is not healthy after ${limit}s: / $home, /api/users/profile/ $api (want 401), /admin/login/ $admin"
    fi
    sleep 3
  done
}

cmd_status() {
  log "Server $HOST"
  ssh "${SSH_OPTS[@]}" "$HOST" \
    "cd '$DEPLOY_PATH' && uptime && docker compose --env-file .env ps --format 'table {{.Name}}\t{{.Status}}'"
  wait_healthy 0
}

cmd_restart() {
  log "Restarting backend, frontend and nginx on $HOST"
  on_server <<'REMOTE'
docker compose --env-file .env up -d
docker compose --env-file .env restart backend frontend nginx
docker compose --env-file .env ps --format 'table {{.Name}}\t{{.Status}}'
REMOTE
  wait_healthy 180
  log "Restart finished"
}

cmd_deploy() {
  local dry_run=0
  case "${1:-}" in
    "") ;;
    --dry-run) dry_run=1 ;;
    *) die "Unknown deploy option: $1" ;;
  esac

  cd "$REPO_ROOT"
  local branch
  branch=$(git rev-parse --abbrev-ref HEAD)
  [[ $branch == main ]] || die "Deploys go from main only, the current branch is $branch"
  git diff --quiet HEAD -- || die "There are uncommitted changes. Commit them first: deploy ships the last commit only."

  if git fetch --quiet origin main 2>/dev/null; then
    local behind ahead
    behind=$(git rev-list --count HEAD..origin/main)
    ahead=$(git rev-list --count origin/main..HEAD)
    ((behind == 0)) || die "Local main is $behind commit(s) behind GitHub. Pull first, or prod would roll back."
    ((ahead == 0)) || echo "Note: $ahead commit(s) are not pushed to GitHub yet, deploying them anyway."
  else
    echo "Note: GitHub is unreachable, skipped the comparison with origin/main."
  fi

  local stage
  stage="/tmp/qoima-deploy-$(git rev-parse --short HEAD)-$$"
  log "Uploading $(git log -1 --format='%h %s')"
  git archive --format=tar HEAD |
    ssh "${SSH_OPTS[@]}" "$HOST" "mkdir -p '$stage' && tar -xf - -C '$stage'"

  if ((dry_run)); then
    log "Dry run: what deploy would change in $DEPLOY_PATH (>f changed or new, *deleting removed)"
  else
    log "Updating files, building and restarting containers, this takes a few minutes"
  fi

  # Same file set as the GitHub workflow: the server keeps its .env, .git and build output.
  on_server "$stage" "$dry_run" <<'REMOTE'
STAGE="$2"
DRY_RUN="$3"
trap 'rm -rf "$STAGE"' EXIT
SYNC_ARGS=(-rlE --checksum --delete
  --exclude .git --exclude .github --exclude '.env*'
  --exclude frontend/.next --exclude frontend/node_modules --exclude __pycache__)
if [ "$DRY_RUN" = 1 ]; then
  rsync "${SYNC_ARGS[@]}" --dry-run --itemize-changes "$STAGE/" ./
  exit 0
fi
rsync "${SYNC_ARGS[@]}" "$STAGE/" ./
sh deploy/ensure-env-domains.sh .env
chmod +x deploy/init-letsencrypt.sh
./deploy/init-letsencrypt.sh
docker compose --env-file .env up -d --build
docker compose --env-file .env exec -T backend python manage.py ensure_superuser
WEBHOOK_URL=$(sed -n 's/^TELEGRAM_WEBHOOK_URL=//p' .env | tail -n 1)
BOT_TOKEN=$(sed -n 's/^TELEGRAM_BOT_TOKEN=//p' .env | tail -n 1)
if [ -n "$WEBHOOK_URL" ] && [ -n "$BOT_TOKEN" ]; then
  docker compose --env-file .env exec -T backend python manage.py set_telegram_webhook "$WEBHOOK_URL"
fi
docker compose --env-file .env restart backend frontend nginx
docker image prune -f
docker compose --env-file .env ps --format 'table {{.Name}}\t{{.Status}}'
REMOTE

  if ((dry_run)); then
    log "Dry run finished, nothing was changed"
    return 0
  fi
  wait_healthy 300
  log "Deployed $(git log -1 --format='%h %s')"
}

[[ -f $SSH_KEY ]] || die "SSH key $SSH_KEY not found. It is created once per Mac and added to the server's ~/.ssh/authorized_keys."

case "${1:-}" in
  restart) cmd_restart ;;
  deploy)
    shift
    cmd_deploy "$@"
    ;;
  status) cmd_status ;;
  *)
    echo "Usage: deploy/prod.sh restart | deploy [--dry-run] | status" >&2
    exit 2
    ;;
esac
