"""Embed two public roots or a deployment-specific root supplied at build time."""

import os
import re
from pathlib import Path
import certifi

Import("env")  # noqa: F821

custom = os.getenv("HADIRKAN_CA_FILE")
if custom:
    pem = Path(custom).read_text(encoding="ascii").strip()
else:
    bundle = Path(certifi.where()).read_text(encoding="utf-8")
    roots = re.findall(
        r"^# Issuer: [^\n]*ISRG Root X[12][^\n]*\n(?:#[^\n]*\n|\n)*(-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----)",
        bundle,
        re.M | re.S,
    )
    if len(roots) != 2:
        raise RuntimeError("Install certifi or set HADIRKAN_CA_FILE to a PEM trust anchor")
    pem = "\n".join(roots)
if not pem.startswith("-----BEGIN CERTIFICATE-----") or "PRIVATE KEY" in pem:
    raise ValueError("Expected public CA certificates only")
target = Path(env.subst("$BUILD_DIR")) / "trust.h"
target.parent.mkdir(exist_ok=True, parents=True)
body = 'static const char ROOTS[] = R"CA(' + pem + '\n)CA";\n'
if not target.exists() or target.read_text() != body:
    target.write_text(body, encoding="ascii", newline="\n")
env.Append(CPPPATH=[str(target.parent)])
