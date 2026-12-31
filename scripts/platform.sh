#!/usr/bin/env bash
# One-stop automation for the containerised platform.
#   ./scripts/platform.sh up       stage PX4 runtime (if needed), build all images, start
#   ./scripts/platform.sh build    (re)build images only
#   ./scripts/platform.sh down     stop platform + every user session container
#   ./scripts/platform.sh status   show platform + session containers
#   ./scripts/platform.sh logs     follow gateway/frontend logs
#   ./scripts/platform.sh restage  re-copy PX4/Gazebo runtime from the host, then rebuild
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

stage()  { ./docker/scripts/stage_px4.sh; }
build()  {
  [[ -d docker/session/stage/px4 ]] || stage
  docker compose --profile build build session
  docker compose build gateway frontend
}
up()     { build; docker compose up -d; status; echo; echo "▶ Open http://localhost:${FRONTEND_PORT:-3000}"; }
sessions_down() {
  ids=$(docker ps -aq --filter label=dronesim.session)
  [[ -n "$ids" ]] && docker rm -f $ids >/dev/null && echo "✓ removed session containers" || true
}
down()   { docker compose down; sessions_down; }
status() {
  docker compose ps
  echo; echo "User sessions:"
  docker ps -a --filter label=dronesim.session \
    --format 'table {{.Names}}\t{{.Status}}\t{{.RunningFor}}'
}

[[ -f .env ]] && set -a && . ./.env && set +a
# Group ids owning the host GPU nodes, so SESSION_GPU=dri sessions can open them
if [[ -z "${SESSION_DRI_GIDS:-}" && -d /dev/dri ]]; then
  SESSION_DRI_GIDS=$(stat -c %g /dev/dri/card* /dev/dri/renderD* 2>/dev/null | sort -u | paste -sd, -)
  export SESSION_DRI_GIDS
fi
case "${1:-up}" in
  up) up ;;
  build) build ;;
  down) down ;;
  status) status ;;
  logs) docker compose logs -f gateway frontend ;;
  stage|restage) stage; build ;;
  *) echo "usage: $0 {up|build|down|status|logs|restage}"; exit 1 ;;
esac
