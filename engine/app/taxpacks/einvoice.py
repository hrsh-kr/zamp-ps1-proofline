"""GST e-invoice QR: a third, independent source for the invoice's key values.

Under India's e-invoicing system the supplier registers each B2B invoice with the Invoice
Registration Portal (IRP), which returns an IRN and a signed QR code: a JWT (RS256) whose
`data` claim carries the seller and buyer GSTINs, invoice number, date, total value, item count,
main HSN and the IRN. Printed on the invoice, it lets the buyer check that the paper copy is the
invoice that was registered. An invoice edited after registration no longer matches its QR.

Production verifies the signature with the IRP's published public key. The demo invoices are
signed with a TEST key (engine/app/taxpacks/einvoice_test_pub.pem), and the UI says so.
"""

import base64
import json
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from PIL import Image

TEST_PUBLIC_KEY = Path(__file__).with_name("einvoice_test_pub.pem")
TRUST_LABEL = "test key (demo); production verifies with the IRP's public key"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign(data: dict[str, Any], private_key_pem: bytes) -> str:
    """Build a signed QR token shaped like the IRP's SignedQRCode (used by the demo renderer)."""
    key = serialization.load_pem_private_key(private_key_pem, password=None)
    assert isinstance(key, rsa.RSAPrivateKey)
    header = _b64url(
        json.dumps({"alg": "RS256", "kid": "TEST", "typ": "JWT"}, separators=(",", ":")).encode()
    )
    claims = {"data": json.dumps(data, separators=(",", ":")), "iss": "NIC (test key)"}
    body = _b64url(json.dumps(claims, separators=(",", ":")).encode())
    signature = key.sign(f"{header}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{body}.{_b64url(signature)}"


def parse(token: str, public_key_pem: bytes | None = None) -> dict[str, Any] | None:
    """Decode a signed QR token: its data, and whether the signature verifies. None if malformed."""
    try:
        header_b64, body_b64, sig_b64 = token.strip().split(".")
        claims = json.loads(_unb64url(body_b64))
        data = (
            json.loads(claims["data"])
            if isinstance(claims.get("data"), str)
            else claims.get("data")
        )
        if not isinstance(data, dict):
            return None
    except (ValueError, KeyError, json.JSONDecodeError):
        return None
    verified = False
    pem = (
        public_key_pem
        if public_key_pem is not None
        else (TEST_PUBLIC_KEY.read_bytes() if TEST_PUBLIC_KEY.exists() else None)
    )
    if pem:
        key = serialization.load_pem_public_key(pem)
        if isinstance(key, rsa.RSAPublicKey):
            try:
                key.verify(
                    _unb64url(sig_b64),
                    f"{header_b64}.{body_b64}".encode(),
                    padding.PKCS1v15(),
                    hashes.SHA256(),
                )
                verified = True
            except InvalidSignature:
                verified = False
    return {"data": data, "signature_valid": verified, "issuer": claims.get("iss")}


def read_qr_tokens(image: Image.Image) -> list[str]:
    """Every QR code on a page image that looks like a signed token (three base64url parts)."""
    import zxingcpp  # imported lazily: only pages being checked need it

    found = []
    for result in zxingcpp.read_barcodes(image):
        text = result.text or ""
        if result.format == zxingcpp.BarcodeFormat.QRCode and text.count(".") == 2:
            found.append(text)
    return found
