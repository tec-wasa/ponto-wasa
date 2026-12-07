"""Lembrete de batida: Web Push (VAPID + aes128gcm), inscrição do aparelho e quem recebe o aviso e quando."""
import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.models import Absence, Company, PunchReminder, PushSubscription, User
from app.services import reminders, webpush
from tests.test_bank_panel import punches
from tests.test_pendencias_painel import _last_month_weekday


def _h(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def _browser():
    """Chaves de um "navegador" de mentira: (chave privada, p256dh, auth)."""
    key = ec.generate_private_key(ec.SECP256R1())
    raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return key, webpush.b64u(raw), webpush.b64u(b"0123456789abcdef")


def _decrypt(body: bytes, ua_key, p256dh: str, auth: str) -> bytes:
    """Decifra como o navegador faria (RFC 8291), para conferir a cifragem."""
    salt, idlen = body[:16], body[20]
    as_raw = body[21:21 + idlen]
    shared = ua_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_raw))
    ikm = _h(_h(webpush.unb64u(auth), shared), b"WebPush: info\x00" + webpush.unb64u(p256dh) + as_raw + b"\x01")
    prk = _h(salt, ikm)
    plain = AESGCM(_h(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]).decrypt(_h(prk, b"Content-Encoding: nonce\x00\x01")[:12],
                                                                                body[21 + idlen:], None)
    assert plain.endswith(b"\x02")
    return plain[:-1]


def test_encryption_and_vapid():
    ua_key, p256dh, auth = _browser()
    body = webpush.encrypt("Olá, lembrete".encode(), p256dh, auth)
    assert int.from_bytes(body[16:20], "big") == 4096 and body[20] == 65
    assert _decrypt(body, ua_key, p256dh, auth).decode() == "Olá, lembrete"

    # a chave VAPID é estável (derivada do SECRET_KEY) e assina o JWT para a origem do serviço de push
    assert webpush.public_key("a" * 40) == webpush.public_key("a" * 40) != webpush.public_key("b" * 40)
    header = webpush.vapid_header("https://fcm.googleapis.com/fcm/send/abc", "https://ponto.exemplo.com.br", "a" * 40)
    token = header.split("t=")[1].split(",")[0]
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64u(header.split("k=")[1]))
    claims = jwt.decode(token, pub, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"] == "https://ponto.exemplo.com.br" and claims["exp"] > datetime.now(UTC).timestamp()
    assert header.split("k=")[1] == webpush.public_key("a" * 40)


def _subscribe(client, headers, endpoint="https://fcm.googleapis.com/fcm/send/aparelho-1"):
    _, p256dh, auth = _browser()
    return client.post("/push/subscribe", headers=headers, json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth},
                                                                 "device": "Android"})


def test_subscribe_and_test(client, world, db, monkeypatch):
    emp = world["emp"]
    assert client.get("/push/key").json()["public_key"] == webpush.public_key()
    assert _subscribe(client, emp, "http://fcm.googleapis.com/x").status_code == 422  # só https
    assert _subscribe(client, emp, "https://127.0.0.1/x").status_code == 422  # nada de IP
    assert _subscribe(client, emp, "https://localhost/x").status_code == 422
    assert client.post("/push/test", headers=emp).status_code == 409
    assert _subscribe(client, emp).status_code == 201
    assert _subscribe(client, emp).status_code == 201  # de novo: atualiza, não duplica
    assert len(client.get("/push/subscriptions", headers=emp).json()) == 1

    sent = []
    monkeypatch.setattr(webpush, "send", lambda endpoint, p, a, msg, contact, **k: sent.append(msg) or webpush.Result(True, 201, False))
    assert client.post("/push/test", headers=emp).json() == {"devices": 1, "sent": 1}
    assert sent[0]["title"] == "Lembrete de ponto"

    # o mesmo aparelho, outra pessoa entra: passa a ser dela
    assert _subscribe(client, world["other"]).status_code == 201
    assert client.get("/push/subscriptions", headers=emp).json() == []
    assert client.post("/push/unsubscribe", headers=world["other"],
                       json={"endpoint": "https://fcm.googleapis.com/fcm/send/aparelho-1"}).json() == {"removed": 1}


def _at(day, hhmm, company):
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=ZoneInfo(company.timezone)).astimezone(UTC).replace(tzinfo=None)


@pytest.fixture()
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(webpush, "send", lambda endpoint, p, a, msg, contact, **k: out.append(msg) or webpush.Result(True, 201, False))
    return out


def test_who_gets_reminded(client, world, db, sent, monkeypatch):
    ana = world["ids"]["emp"]
    user = db.get(User, ana)
    user.admitted_at = (datetime.now(UTC) - timedelta(days=200)).date()
    db.commit()
    company = db.get(Company, user.company_id)
    assert _subscribe(client, world["emp"]).status_code == 201
    d = _last_month_weekday()

    assert reminders.run_once(db, _at(d, "08:05", company)) == []  # ainda dentro dos 10 minutos
    assert reminders.run_once(db, _at(d, "08:12", company)) == [(ana, "entrada")]
    assert "entrada (08:00)" in sent[-1]["body"] and sent[-1]["url"] == "/"
    assert reminders.run_once(db, _at(d, "08:20", company)) == []  # ainda não passaram 10 minutos do primeiro aviso
    assert reminders.run_once(db, _at(d, "08:22", company)) == [(ana, "entrada")]  # 2º aviso, mesma tag: substitui o anterior
    assert sent[-1]["title"] == "Lembrete de ponto (2º aviso)" and sent[-1]["tag"] == sent[-2]["tag"]
    assert reminders.run_once(db, _at(d, "08:32", company)) == [(ana, "entrada")]  # 3º e último
    assert reminders.run_once(db, _at(d, "08:45", company)) == []  # no máximo 3 avisos
    assert reminders.run_once(db, _at(d, "09:30", company)) == []  # janela passou
    assert db.query(PunchReminder).one().sends == 3

    punches(db, ana, d, [("08:03", "entrada")])
    assert reminders.run_once(db, _at(d, "12:15", company)) == [(ana, "inicio_intervalo")]
    punches(db, ana, d, [("12:01", "inicio_intervalo"), ("13:02", "fim_intervalo"), ("17:00", "saida")])
    assert reminders.run_once(db, _at(d, "17:15", company)) == []  # bateu tudo

    # fim de semana e dia com ausência: nada
    sat = d + timedelta(days=(5 - d.weekday()) % 7 or 7)
    assert reminders.run_once(db, _at(sat, "08:12", company)) == []
    other = d - timedelta(days=1 if d.weekday() else 3)
    db.add(Absence(company_id=company.id, user_id=ana, kind="ferias", start_date=other, end_date=other, reason="x", status="approved",
                   created_by=ana))
    db.commit()
    assert reminders.run_once(db, _at(other, "08:12", company)) == []
    assert db.query(PunchReminder).count() == 2

    # aparelho que sumiu (410) é apagado
    monkeypatch.setattr(webpush, "send", lambda *a, **k: webpush.Result(False, 410, True))
    assert reminders.run_once(db, _at(d - timedelta(days=7), "08:12", company)) == [(ana, "entrada")]
    db.expire_all()
    assert db.query(PushSubscription).filter(PushSubscription.user_id == ana).count() == 0
