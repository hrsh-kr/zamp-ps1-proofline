#!/usr/bin/env bash
# Rotate the shared demo login (run after the interview, or whenever the login was shared).
# Generates a new password, stores it in .secrets, puts its bcrypt hash in the server
# Caddyfile and redeploys. The new password is never printed; read it from .secrets.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

PW=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20)
HASH=$(printf '%s\n%s\n' "$PW" "$PW" | docker run -i --rm caddy:2-alpine caddy hash-password 2>/dev/null | tail -1)
[[ "$HASH" == \$2a\$* ]] || { echo "hashing failed; nothing changed" >&2; exit 1; }

python3 - "$HERE" "$PW" "$HASH" <<'PY'
import re, sys
from pathlib import Path
here, pw, new_hash = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
sec = here / ".secrets"
sec.write_text(re.sub(r"(?m)^password=.*$", f"password={pw}", sec.read_text()))
cf = here / ".Caddyfile.server"
text, n = re.subn(r"\$2a\$\S+", new_hash.replace("\\", "\\\\"), cf.read_text())
assert n == 1, "expected exactly one login hash in .Caddyfile.server"
cf.write_text(text)
PY
chmod 600 "$HERE/.secrets" "$HERE/.Caddyfile.server"

"$HERE/ship.sh"
echo "rotated: the new password is in infra/deploy/.secrets; the old one no longer works."
