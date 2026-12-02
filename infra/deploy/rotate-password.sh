#!/usr/bin/env bash
# Change the shared demo login, then redeploy and prove it works.
#   infra/deploy/rotate-password.sh            # generate a random password
#   infra/deploy/rotate-password.sh --custom   # type your own (hidden, asked twice)
# The password is stored in .secrets (never printed) and its bcrypt hash goes into the server
# Caddyfile. All or nothing: if the deploy fails, or the new login doesn't get HTTP 200 on the
# live site afterwards, the old files are restored and redeployed, so the file and the site
# never disagree. The old password stops working only once the new one is proven.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SEC="$HERE/.secrets"
CF="$HERE/.Caddyfile.server"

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
cp -p "$CF" "$BACKUP/caddyfile"

rollback() {
  echo "FAILED: $1. Restoring the previous login and redeploying it..." >&2
  cp -p "$BACKUP/secrets" "$SEC"
  cp -p "$BACKUP/caddyfile" "$CF"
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
cf = here / ".Caddyfile.server"
text, n = re.subn(r"\$2a\$\S+", lambda _: new_hash, cf.read_text())
assert n == 1, "expected exactly one login hash in .Caddyfile.server"
cf.write_text(text)
PY
chmod 600 "$SEC" "$CF"

"$HERE/ship.sh" || rollback "the deploy failed"

# Prove it: the new login must get 200 on the live site (the password goes to curl on stdin).
read -r _ HOST < "$HERE/.cloudfront"
USER_NAME=$(sed -n 's/^user=//p' "$SEC")
for attempt in 1 2 3 4 5 6; do
  CODE=$(printf 'user = "%s:%s"\n' "$USER_NAME" "$PW" | curl -s -o /dev/null -w '%{http_code}' --config - "https://$HOST/api/health" || true)
  [[ "$CODE" == "200" ]] && break
  sleep 5
done
unset PW
[[ "$CODE" == "200" ]] || rollback "the new login got HTTP $CODE on the live site, not 200"

rm -rf "$BACKUP"
echo "changed and verified (HTTP 200): the new password is in infra/deploy/.secrets; the old one no longer works."
