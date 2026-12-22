"""Meldungen an Handys schicken (Web Push): Verschlüsselung nach RFC 8291, Ausweis des Absenders nach RFC 8292 (VAPID).

Der Weg geht über den Dienst des Handy-Herstellers (Apple, Google, Mozilla). Der Inhalt ist für das Handy verschlüsselt,
der Dienst sieht nur, dass eine Meldung ankommt."""
from __future__ import annotations

import base64
import json
import os
import struct
import time
from urllib.parse import urlsplit

# Nur echte Push-Dienste: Die Adresse kommt vom Handy, der PC soll darüber nichts anderes aufrufen können
_HOSTS = ("web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com")
_SUFFIXES = (".push.apple.com", ".notify.windows.com")
_CONTACT = "mailto:wai-studio@example.com"  # Pflichtfeld – bewusst ohne Angaben zum Nutzer


class Gone(Exception):
    """Das Handy nimmt keine Meldungen mehr an (App gelöscht, Meldungen verboten)."""


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def allowed(endpoint: str) -> bool:
    try:
        u = urlsplit(endpoint)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return False
    return u.scheme == "https" and port in (None, 443) and "@" not in u.netloc and len(endpoint) < 2000 \
        and (host in _HOSTS or host.endswith(_SUFFIXES))


def _raw_public(key) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def _load(private: str):
    from cryptography.hazmat.primitives.asymmetric import ec
    return ec.derive_private_key(int.from_bytes(unb64(private), "big"), ec.SECP256R1())


def new_key() -> str:
    from cryptography.hazmat.primitives.asymmetric import ec
    return b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))


def public_key(private: str) -> str:
    return b64(_raw_public(_load(private)))


def check_keys(p256dh: str, auth: str):
    """Fehler, wenn die Schlüssel vom Handy nicht stimmen (falsche Länge, kein Punkt auf der Kurve)."""
    from cryptography.hazmat.primitives.asymmetric import ec
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))
    if len(unb64(auth)) != 16:
        raise ValueError("auth")


def encrypt(data: bytes, p256dh: str, auth: str, *, _key=None, _salt: bytes | None = None) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def hkdf(salt, ikm, info, n):
        return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt, info=info).derive(ikm)

    ua = unb64(p256dh)
    key = _key or ec.generate_private_key(ec.SECP256R1())
    mine, salt = _raw_public(key), _salt or os.urandom(16)
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua))
    ikm = hkdf(unb64(auth), shared, b"WebPush: info\0" + ua + mine, 32)
    cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16)
    nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12)
    return salt + struct.pack(">IB", 4096, len(mine)) + mine + AESGCM(cek).encrypt(nonce, data + b"\x02", None)


def _token(endpoint: str, private: str) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urlsplit(endpoint)
    parts = ({"typ": "JWT", "alg": "ES256"},
             {"aud": f"https://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": _CONTACT})
    head = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in parts)
    r, s = decode_dss_signature(_load(private).sign(head.encode(), ec.ECDSA(hashes.SHA256())))
    return f"{head}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def send(sub: dict, message: dict, private: str):
    """Eine Meldung schicken. Gone: Anmeldung verfallen, sonst RuntimeError mit dem Grund."""
    import requests
    if not allowed(sub["endpoint"]):
        raise RuntimeError("Unbekannter Push-Dienst")
    body = encrypt(json.dumps(message, ensure_ascii=False).encode("utf-8"), sub["p256dh"], sub["auth"])
    r = requests.post(sub["endpoint"], data=body, timeout=20, allow_redirects=False, headers={
        "Authorization": f"vapid t={_token(sub['endpoint'], private)}, k={public_key(private)}",
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "3600", "Urgency": "high"})
    if r.status_code in (404, 410):
        raise Gone
    if r.status_code >= 300:
        raise RuntimeError(f"Push-Dienst antwortet {r.status_code}: {r.text[:200]}")
