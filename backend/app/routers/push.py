"""Lembrete de batida: inscrição do aparelho em notificações (Web Push), teste e saída."""
import ipaddress
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import PushSubscription, User
from ..services import reminders, webpush

router = APIRouter(tags=["lembrete"])


class Keys(BaseModel):
    p256dh: str = Field(min_length=40, max_length=200)
    auth: str = Field(min_length=10, max_length=100)


class SubscribeIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=2000)
    keys: Keys
    device: str | None = Field(None, max_length=200)


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=2000)


def _safe_endpoint(url: str) -> str:
    """Só endereços https públicos (o serviço de push do navegador): o servidor faz POST neles."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise HTTPException(422, "Endereço de notificação inválido")
    try:
        ipaddress.ip_address(host)
        raise HTTPException(422, "Endereço de notificação inválido")
    except ValueError:
        pass
    return url


def _origin(request: Request) -> str:
    origin = request.headers.get("origin") or f"{request.url.scheme}://{request.url.netloc}"
    return origin if origin.startswith("https://") else "mailto:lembrete@ponto.invalid"


def _mine(db: Session, user: User) -> list[PushSubscription]:
    return db.execute(select(PushSubscription).where(PushSubscription.user_id == user.id).order_by(PushSubscription.id)).scalars().all()


@router.get("/push/key")
def push_key():
    """Chave pública VAPID para o navegador se inscrever."""
    return {"public_key": webpush.public_key(), "delay_minutes": reminders.DELAY}


@router.get("/push/subscriptions")
def my_devices(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [{"id": s.id, "device": s.device, "created_at": s.created_at, "last_success_at": s.last_success_at,
             "endpoint_end": s.endpoint[-12:]} for s in _mine(db, user)]


@router.post("/push/subscribe", status_code=201)
def subscribe(body: SubscribeIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Liga o lembrete neste aparelho. Um aparelho pertence a uma pessoa só: se outra pessoa entrar nele, passa a ser dela."""
    if not user.tracks_time:
        raise HTTPException(422, "Você não registra ponto: não há batidas para lembrar")
    endpoint = _safe_endpoint(body.endpoint)
    sub = db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).scalars().first()
    if sub is None:
        sub = PushSubscription(endpoint=endpoint)
        db.add(sub)
    sub.company_id, sub.user_id = user.company_id, user.id
    sub.p256dh, sub.auth, sub.device, sub.origin, sub.failures = body.keys.p256dh, body.keys.auth, body.device, _origin(request), 0
    db.commit()
    return {"id": sub.id}


@router.post("/push/unsubscribe")
def unsubscribe(body: EndpointIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Desliga o lembrete neste aparelho."""
    gone = 0
    for s in _mine(db, user):
        if s.endpoint == body.endpoint:
            db.delete(s)
            gone += 1
    db.commit()
    return {"removed": gone}


@router.post("/push/test")
def test_push(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Manda uma notificação de teste para os aparelhos da pessoa."""
    subs = _mine(db, user)
    if not subs:
        raise HTTPException(409, "Nenhum aparelho com o lembrete ligado")
    sent = reminders.deliver(db, subs, {"title": "Lembrete de ponto", "body": "Tudo certo: este aparelho vai receber os lembretes de batida.",
                                        "url": "/", "tag": "ponto-teste"}, datetime.now(UTC).replace(tzinfo=None))
    db.commit()
    return {"devices": len(subs), "sent": sent}
