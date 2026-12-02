#!/usr/bin/env bash
# Build images locally (same arm64 arch as the t4g server), load them on the server, restart.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
"$HERE/allow-my-ip.sh"
read -r _ IP < "$HERE/.instance"
SSH=(ssh -i "$HOME/.ssh/proofline-key.pem" -o ConnectTimeout=15 "ec2-user@$IP")

# Server Caddyfile = template + the existing login hash; the CloudFront secret check is kept
# only once cloudfront.sh has created a secret (otherwise it would lock everyone out).
HASH=$(grep -oE '\$2a\$[^[:space:]]+' "$HERE/.Caddyfile.server")
if grep -q '^ORIGIN_SECRET=' "$HERE/.env.prod"; then
  sed -e "s#{\$BASIC_USER} {\$BASIC_HASH}#zamp $HASH#" "$HERE/Caddyfile.prod" > "$HERE/.Caddyfile.server"
else
  sed -e "s#{\$BASIC_USER} {\$BASIC_HASH}#zamp $HASH#" -e '/# cf-begin/,/# cf-end/d' "$HERE/Caddyfile.prod" > "$HERE/.Caddyfile.server"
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
