"""Create local configuration without replacing existing files."""

import base64
import os
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text(encoding="utf-8")
key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
with os.fdopen(
    os.open(root / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
) as target:
    target.write(
        template.replace("JWT_SECRET=", "JWT_SECRET=" + secrets.token_urlsafe(48)).replace(
            "APP_ENCRYPTION_KEY=", "APP_ENCRYPTION_KEY=" + key
        )
    )
print("Created app/.env. Review the public origin and database connection before use.")
