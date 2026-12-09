"""Print a signed Sponsor QR payload for local redemption."""

import hashlib
import hmac
import json
import os
from uuid import uuid4


def generar_qr_fisico():
    secret = os.environ.get("QR_SECRET_KEY")
    if not secret:
        raise SystemExit("Configurá QR_SECRET_KEY con la misma clave que usa el NCT.")
    nonce = f"QR_{uuid4().hex}"
    signature = hmac.new(secret.encode(), nonce.encode(), hashlib.sha256).hexdigest()
    return {"nonce": nonce, "firma_hmac": signature}


if __name__ == "__main__":
    print(json.dumps(generar_qr_fisico()))
