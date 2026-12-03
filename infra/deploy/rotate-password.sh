#!/usr/bin/env bash
# Change the shared demo login, then redeploy and prove it works.
#   infra/deploy/rotate-password.sh            # generate a random password
#   infra/deploy/rotate-password.sh --custom   # type your own (hidden, asked twice)
# The password is stored in .secrets (never printed) and its bcrypt hash goes into .env.prod
# (PROOFLINE_LOGIN_HASH, base64), which the engine's sign-in reads. The session secret
# (PROOFLINE_SESSION_SECRET) is replaced too, so cookies issued under the old password stop working
# at once instead of lasting up to 12 hours. All or nothing: if the deploy
# fails, or signing in with the new password doesn't succeed on the live site afterwards, the old
# files are restored and redeployed, so the file and the site never disagree.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SEC="$HERE/.secrets"
ENVF="$HERE/.env.prod"

if [[ "${1:-}" == "--custom" ]]; then
  read -rsp "New demo password (min 12 characters): " PW; echo
  read -rsp "Type it again: " PW2; echo
  [[ "$PW" == "$PW2" ]] || { echo "the two entries differ; nothing changed" >&2; exit 1; }
  [[ ${#PW} -ge 12 ]] || { echo "use at least 12 characters; nothing changed" >&2; exit 1; }
  [[ "$PW" != *$'\n'* && "$PW" != *" "* && "$PW" != *'"'* ]] || {
    echo "no spaces, quotes or line breaks, please; nothing changed" >&2; exit 1; }
  unset PW2
else
  PW=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20)
fi

HASH=$(printf '%s\n%s\n' "$PW" "$PW" | docker run -i --rm caddy:2-alpine caddy hash-password 2>/dev/null | tail -1)
[[ "$HASH" == \$2a\$* ]] || { echo "hashing failed (is Docker running?); nothing changed" >&2; exit 1; }

# Keep the current files so any failure can put everything back.
BACKUP="$(mktemp -d)"
chmod 700 "$BACKUP"
cp -p "$SEC" "$BACKUP/secrets"
cp -p "$ENVF" "$BACKUP/envprod"

rollback() {
  echo "FAILED: $1. Restoring the previous login and redeploying it..." >&2
  cp -p "$BACKUP/secrets" "$SEC"
  cp -p "$BACKUP/envprod" "$ENVF"
  if "$HERE/ship.sh" >/dev/null 2>&1; then
    echo "Restored: the previous password (in .secrets) is live again. Nothing changed." >&2
  else
    echo "Restore deploy ALSO failed: run infra/deploy/ship.sh by hand, then check the login." >&2
  fi
  rm -rf "$BACKUP"
  exit 1
}

# The password reaches python on file descriptor 3, not the command line (so it isn't
# visible in the process list).
python3 - "$HERE" "$HASH" 3< <(printf '%s' "$PW") <<'PY'
import os, re, sys
from pathlib import Path
here, new_hash = Path(sys.argv[1]), sys.argv[2]
pw = os.fdopen(3).read()
sec = here / ".secrets"
sec.write_text(re.sub(r"(?m)^password=.*$", lambda _: f"password={pw}", sec.read_text()))
import base64
env = here / ".env.prod"
b64 = base64.b64encode(new_hash.encode()).decode()
text, n = re.subn(r"(?m)^PROOFLINE_LOGIN_HASH=.*$", lambda _: f"PROOFLINE_LOGIN_HASH={b64}", env.read_text())
assert n == 1, "expected exactly one PROOFLINE_LOGIN_HASH line in .env.prod"
import secrets
text, n = re.subn(r"(?m)^PROOFLINE_SESSION_SECRET=.*$", lambda _: f"PROOFLINE_SESSION_SECRET={secrets.token_hex(32)}", text)
assert n == 1, "expected exactly one PROOFLINE_SESSION_SECRET line in .env.prod"
env.write_text(text)
PY
chmod 600 "$SEC" "$ENVF"

"$HERE/ship.sh" || rollback "the deploy failed"

# Prove it: signing in with the new password must succeed on the live site (the JSON body,
# password included, goes to curl on stdin, not the command line).
read -r _ HOST < "$HERE/.cloudfront"
USER_NAME=$(sed -n 's/^user=//p' "$SEC")
for attempt in 1 2 3 4 5 6; do
  CODE=$(python3 -c 'import json,sys; print(json.dumps({"username": sys.argv[1], "password": sys.stdin.read().rstrip("\n")}))' "$USER_NAME" <<<"$PW" \
    | curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' --data @- "https://$HOST/api/auth/login" || true)
  [[ "$CODE" == "200" ]] && break
  sleep 5
done
unset PW
[[ "$CODE" == "200" ]] || rollback "signing in with the new password got HTTP $CODE on the live site, not 200"

rm -rf "$BACKUP"
echo "changed and verified (HTTP 200): the new password is in infra/deploy/.secrets; the old one no longer works."
