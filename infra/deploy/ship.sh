#!/usr/bin/env bash
# Build images locally (same arm64 arch as the t4g server), load them on the server, restart.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
"$HERE/allow-my-ip.sh"
read -r _ IP < "$HERE/.instance"
SSH=(ssh -i "$HOME/.ssh/proofline-key.pem" -o ConnectTimeout=15 "ec2-user@$IP")

# Server Caddyfile = the template; the CloudFront secret check is kept only once cloudfront.sh
# has created a secret (otherwise it would lock everyone out). The login lives in .env.prod.
grep -q '^PROOFLINE_LOGIN_HASH=' "$HERE/.env.prod" || { echo "no login in .env.prod; not deploying" >&2; exit 1; }
if grep -q '^ORIGIN_SECRET=' "$HERE/.env.prod"; then
  cp "$HERE/Caddyfile.prod" "$HERE/.Caddyfile.server"
else
  sed -e '/# cf-begin/,/# cf-end/d' "$HERE/Caddyfile.prod" > "$HERE/.Caddyfile.server"
fi
chmod 600 "$HERE/.Caddyfile.server"

docker build --platform linux/arm64 -t proofline-engine:latest "$ROOT/engine"
docker build --platform linux/arm64 -t proofline-web:latest "$ROOT/glass"
docker save proofline-engine:latest proofline-web:latest | gzip -1 | "${SSH[@]}" 'gunzip | docker load'
scp -i "$HOME/.ssh/proofline-key.pem" "$HERE/compose.prod.yml" "ec2-user@$IP:proofline/compose.yml"
scp -i "$HOME/.ssh/proofline-key.pem" "$HERE/.env.prod" "ec2-user@$IP:proofline/.env"
scp -i "$HOME/.ssh/proofline-key.pem" "$HERE/.Caddyfile.server" "ec2-user@$IP:proofline/Caddyfile.prod"
"${SSH[@]}" 'chmod 600 proofline/.env proofline/Caddyfile.prod'
# Caddy reads its config (including the demo login) only at start, and its admin API is off, so
# restart the web container every time: a changed login must take effect (a few seconds' blip).
"${SSH[@]}" 'cd proofline && docker compose up -d && docker compose restart web >/dev/null && docker image prune -f >/dev/null && docker compose ps --format "{{.Service}} {{.Status}}"'
