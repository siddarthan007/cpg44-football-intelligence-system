#!/usr/bin/env bash
# Deploy (or update) the CPG44 relay on the VPS in one command.
#
#   First time:   CPG44_RELAY_TOKEN=<the token in your laptop's .env> scripts/deploy_hostinger_relay.sh
#   Every update: git pull && scripts/deploy_hostinger_relay.sh
#
# What it does:
#   1. Keeps the settings in .relay.env next to this repo (private, git-ignored),
#      so later runs need no arguments. The token must match the laptop's .env
#      and the vest firmware; it is never generated here.
#   2. Builds and starts the relay, and waits until it answers.
#   3. Starts a TURN server (coturn) for phone video, unless CPG44_TURN=off:
#      a secret is generated once, the public IP is detected, and the firewall
#      ports are opened when ufw is active. The relay hands phones and laptops
#      short-lived TURN passwords; the secret never leaves this server.
#   4. Prints what to put in the Caddyfile and how to check it all.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
COMPOSE_FILE="$ROOT_DIR/docker-compose.server.yml"
PROJECT_NAME="cpg44-telemetry"
SETTINGS="$ROOT_DIR/.relay.env"
cd "$ROOT_DIR"

say() { printf '\n== %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- settings
# Values given on the command line win; otherwise the saved ones are used.
given_token="${CPG44_RELAY_TOKEN:-}"; given_turn="${CPG44_TURN:-}"; given_ip="${CPG44_TURN_IP:-}"
# An older deployment kept the token in .env; read it, then the saved settings.
for f in "$ROOT_DIR/.env" "$SETTINGS"; do
  if [[ -f "$f" ]]; then
    set -a; # shellcheck disable=SC1090
    source "$f"; set +a
  fi
done
[[ -n "$given_token" ]] && CPG44_RELAY_TOKEN="$given_token"
[[ -n "$given_turn" ]] && CPG44_TURN="$given_turn"
[[ -n "$given_ip" ]] && CPG44_TURN_IP="$given_ip"

CPG44_RELAY_PORT="${CPG44_RELAY_PORT:-18081}"
CPG44_TURN="${CPG44_TURN:-on}"
CPG44_TURN_PORT="${CPG44_TURN_PORT:-3478}"
CPG44_TURN_MIN_PORT="${CPG44_TURN_MIN_PORT:-49160}"
CPG44_TURN_MAX_PORT="${CPG44_TURN_MAX_PORT:-49200}"

if [[ -z "${CPG44_RELAY_TOKEN:-}" ]]; then
  fail "No relay token yet. Run once with the token from your laptop's .env:
  CPG44_RELAY_TOKEN=<token> $0"
fi
(( ${#CPG44_RELAY_TOKEN} >= 32 )) || fail "CPG44_RELAY_TOKEN must contain at least 32 characters."
[[ "$CPG44_RELAY_PORT" =~ ^[0-9]+$ ]] && (( CPG44_RELAY_PORT >= 1024 && CPG44_RELAY_PORT <= 65535 )) \
  || fail "CPG44_RELAY_PORT must be a free port from 1024 to 65535."

command -v docker >/dev/null 2>&1 || fail "Docker is required."
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is required (docker compose)."

# ---------------------------------------------------------------- TURN
if [[ "$CPG44_TURN" == "on" ]]; then
  if [[ -z "${CPG44_TURN_SECRET:-}" ]]; then
    CPG44_TURN_SECRET="$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
    echo "Generated a TURN secret (kept in .relay.env)."
  fi
  if [[ -z "${CPG44_TURN_IP:-}" ]]; then
    CPG44_TURN_IP="$(curl -4 -fsS --max-time 5 https://api.ipify.org 2>/dev/null \
      || curl -4 -fsS --max-time 5 https://ifconfig.me 2>/dev/null || true)"
    [[ "$CPG44_TURN_IP" =~ ^[0-9]+(\.[0-9]+){3}$ ]] \
      || fail "Could not detect this server's public IPv4. Run again with CPG44_TURN_IP=<public IP>."
    echo "Public IP for TURN: $CPG44_TURN_IP"
  fi
  # TURN must be reached on the plain IP: Cloudflare's proxy does not carry it.
  CPG44_TURN_URLS="turn:$CPG44_TURN_IP:$CPG44_TURN_PORT?transport=udp,turn:$CPG44_TURN_IP:$CPG44_TURN_PORT?transport=tcp"
else
  CPG44_TURN_URLS=""
fi

umask 077
cat > "$SETTINGS" <<EOF
# CPG44 relay settings, written by scripts/deploy_hostinger_relay.sh. Private: do not commit.
CPG44_RELAY_TOKEN=$CPG44_RELAY_TOKEN
CPG44_RELAY_PORT=$CPG44_RELAY_PORT
CPG44_TURN=$CPG44_TURN
CPG44_TURN_SECRET=${CPG44_TURN_SECRET:-}
CPG44_TURN_IP=${CPG44_TURN_IP:-}
CPG44_TURN_PORT=$CPG44_TURN_PORT
CPG44_TURN_MIN_PORT=$CPG44_TURN_MIN_PORT
CPG44_TURN_MAX_PORT=$CPG44_TURN_MAX_PORT
EOF
chmod 600 "$SETTINGS"
export CPG44_RELAY_TOKEN CPG44_RELAY_PORT CPG44_TURN_URLS CPG44_TURN_SECRET CPG44_TURN_IP \
  CPG44_TURN_PORT CPG44_TURN_MIN_PORT CPG44_TURN_MAX_PORT

# ---------------------------------------------------------------- relay
say "Relay"
if command -v ss >/dev/null 2>&1 && ss -H -ltn "sport = :$CPG44_RELAY_PORT" | grep -q .; then
  existing="$(docker compose -p "$PROJECT_NAME" -f "$COMPOSE_FILE" ps --quiet relay 2>/dev/null || true)"
  [[ -n "$existing" ]] || fail "Port $CPG44_RELAY_PORT is used by something else. Set CPG44_RELAY_PORT to a free port."
fi
docker compose -p "$PROJECT_NAME" -f "$COMPOSE_FILE" up -d --build relay
for _ in {1..30}; do
  curl -fsS "http://127.0.0.1:$CPG44_RELAY_PORT/health" >/dev/null 2>&1 && { healthy=1; break; }
  sleep 1
done
if [[ "${healthy:-0}" -ne 1 ]]; then
  docker compose -p "$PROJECT_NAME" -f "$COMPOSE_FILE" logs --tail=80 relay
  fail "The relay did not become healthy."
fi
echo "Relay healthy on 127.0.0.1:$CPG44_RELAY_PORT."

# ---------------------------------------------------------------- TURN server
if [[ "$CPG44_TURN" == "on" ]]; then
  say "TURN server (phone video)"
  docker compose -p "$PROJECT_NAME" -f "$COMPOSE_FILE" --profile turn up -d turn
  if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
    ufw allow "$CPG44_TURN_PORT/udp" >/dev/null && ufw allow "$CPG44_TURN_PORT/tcp" >/dev/null \
      && ufw allow "$CPG44_TURN_MIN_PORT:$CPG44_TURN_MAX_PORT/udp" >/dev/null \
      && echo "Firewall (ufw): opened $CPG44_TURN_PORT udp+tcp and $CPG44_TURN_MIN_PORT-$CPG44_TURN_MAX_PORT udp." \
      || echo "Could not change ufw (run as root): open $CPG44_TURN_PORT udp+tcp and $CPG44_TURN_MIN_PORT-$CPG44_TURN_MAX_PORT udp."
  fi
  sleep 2
  if command -v ss >/dev/null 2>&1 && ss -H -lun "sport = :$CPG44_TURN_PORT" | grep -q .; then
    echo "TURN listening on $CPG44_TURN_IP:$CPG44_TURN_PORT."
  else
    # coturn prints its whole help on a bad option; show the line that matters
    docker compose -p "$PROJECT_NAME" -f "$COMPOSE_FILE" --profile turn logs --tail=400 turn 2>&1 \
      | grep -iE "bad configuration|error|cannot|unknown|invalid" | tail -5 || true
    fail "The TURN server is not listening on port $CPG44_TURN_PORT (full log: docker compose -p $PROJECT_NAME --profile turn logs turn)."
  fi
  echo "Also open these in the hosting provider's firewall panel if it has one:"
  echo "  UDP and TCP $CPG44_TURN_PORT, UDP $CPG44_TURN_MIN_PORT-$CPG44_TURN_MAX_PORT"
else
  docker compose -p "$PROJECT_NAME" -f "$COMPOSE_FILE" --profile turn stop turn >/dev/null 2>&1 || true
  echo "TURN is off (CPG44_TURN=off): phone video uses a direct link or the slower relay fallback."
fi

# ---------------------------------------------------------------- next steps
say "Done"
cat <<EOF
Caddy site block (add once, then reload Caddy the usual way):

  cpg44.nivaspms.com {
      encode zstd gzip
      reverse_proxy 127.0.0.1:$CPG44_RELAY_PORT
  }

Check from anywhere:
  curl -fsS https://cpg44.nivaspms.com/health

Phone video: pair a phone on the laptop's Cameras page. With TURN on, the
status reads "Live, direct" even across campus Wi-Fi or mobile data.
Next update: git pull && scripts/deploy_hostinger_relay.sh
EOF
