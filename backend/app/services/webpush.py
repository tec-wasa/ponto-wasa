"""Web Push (notificações no celular/navegador) sem dependência extra: VAPID (RFC 8292) e conteúdo cifrado aes128gcm (RFC 8291).

A chave VAPID é derivada do SECRET_KEY: não há chave a gerar nem a guardar, e ela não muda entre reinícios. Trocar o
SECRET_KEY invalida as inscrições (cada pessoa liga o lembrete de novo).
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..config import settings

# ordem do grupo da curva P-256
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def _raw(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def vapid_private(secret: str | None = None) -> ec.EllipticCurvePrivateKey:
    seed = _hmac((secret or settings.secret_key).encode(), b"ponto-vapid-p256")
    return ec.derive_private_key(int.from_bytes(seed, "big") % (_N - 1) + 1, ec.SECP256R1())


def public_key(secret: str | None = None) -> str:
    """Chave pública VAPID (applicationServerKey) em base64url, para o navegador se inscrever."""
    return b64u(_raw(vapid_private(secret).public_key()))


def encrypt(payload: bytes, p256dh: str, auth: str, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """Corpo da mensagem cifrado (Content-Encoding: aes128gcm), num único registro."""
    ua_pub_raw = unb64u(p256dh)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_raw)
    as_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_pub_raw = _raw(as_key.public_key())
    shared = as_key.exchange(ec.ECDH(), ua_pub)
    prk_key = _hmac(unb64u(auth), shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_pub_raw + as_pub_raw + b"\x01")
    salt = salt or os.urandom(16)
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack(">IB", 4096, len(as_pub_raw)) + as_pub_raw + body


def vapid_header(endpoint: str, contact: str, secret: str | None = None) -> str:
    parts = urlsplit(endpoint)
    key = vapid_private(secret)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    token = jwt.encode({"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": contact}, pem, algorithm="ES256")
    return f"vapid t={token}, k={b64u(_raw(key.public_key()))}"


@dataclass
class Result:
    ok: bool
    status: int
    gone: bool  # a inscrição não existe mais (404/410): apague


def send(endpoint: str, p256dh: str, auth: str, message: dict, contact: str, ttl: int = 900, timeout: float = 10) -> Result:
    """Envia uma notificação. Não levanta exceção: devolve o resultado."""
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), p256dh, auth)
    req = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": "high",
        "Authorization": vapid_header(endpoint, contact),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:  # noqa: S310 - endpoint vem do navegador (https)
            return Result(200 <= res.status < 300, res.status, False)
    except urllib.error.HTTPError as e:
        return Result(False, e.code, e.code in (404, 410))
    except (urllib.error.URLError, TimeoutError, OSError):
        return Result(False, 0, False)
