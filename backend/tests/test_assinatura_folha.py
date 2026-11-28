"""Assinatura eletrônica da folha de ponto: pedido em lote (mês fechado), assinatura com senha, discordância e reabertura."""
import hashlib
import io
import zipfile
from datetime import date

from pypdf import PdfReader
from sqlalchemy import select

from app.models import AuditLog, MirrorSignature
from tests.conftest import PASSWORD


def _last_month() -> str:
    t = date.today()
    return f"{t.year - (t.month == 1)}-{(t.month - 2) % 12 + 1:02d}"


def test_request_sign_disagree_and_reopen(client, world, db):
    hr, emp, other, mgr = world["hr"], world["emp"], world["other"], world["mgr"]
    ids = world["ids"]
    month = _last_month()

    # só depois do fechamento: a folha não pode mudar depois de enviada
    assert client.post("/signatures/request", headers=hr, json={"month": month}).status_code == 409
    assert client.post(f"/closings/{month}", headers=hr).status_code == 200
    assert client.post("/signatures/request", headers=mgr, json={"month": month}).status_code == 403
    r = client.post("/signatures/request", headers=hr, json={"month": month})
    assert r.status_code == 200 and r.json()["created"] >= 3
    again = client.post("/signatures/request", headers=hr, json={"month": month}).json()
    assert again["created"] == 0 and again["skipped"] == r.json()["created"]

    # a pessoa vê o pedido e o documento; outro colaborador não
    mine = client.get("/signatures/mine", headers=emp).json()
    assert mine["pending"] == 1
    sig_id = mine["items"][0]["id"]
    doc = client.get(f"/signatures/{sig_id}/pdf", headers=emp)
    assert doc.status_code == 200 and doc.headers["content-type"] == "application/pdf"
    assert hashlib.sha256(doc.content).hexdigest() == mine["items"][0]["sha256"]
    assert client.get(f"/signatures/{sig_id}/pdf", headers=other).status_code == 404
    assert client.post(f"/signatures/{sig_id}/sign", headers=other, json={"password": PASSWORD}).status_code == 404

    # assinar: senha errada não assina; a certa assina e o PDF ganha o comprovante
    assert client.post(f"/signatures/{sig_id}/sign", headers=emp, json={"password": "errada-123"}).status_code == 403
    assert client.post(f"/signatures/{sig_id}/sign", headers=emp, json={}).status_code == 403
    s = client.post(f"/signatures/{sig_id}/sign", headers=emp, json={"password": PASSWORD})
    assert s.status_code == 200 and s.json()["status"] == "signed" and s.json()["method"] == "senha"
    assert client.post(f"/signatures/{sig_id}/sign", headers=emp, json={"password": PASSWORD}).status_code == 409
    signed = client.get(f"/signatures/{sig_id}/pdf", headers=hr)
    pages = PdfReader(io.BytesIO(signed.content)).pages
    assert len(pages) == len(PdfReader(io.BytesIO(doc.content)).pages) + 1
    receipt = pages[-1].extract_text()
    assert "Comprovante de assinatura" in receipt and mine["items"][0]["sha256"] in receipt.replace("\n", "")
    row = db.get(MirrorSignature, sig_id)
    db.refresh(row)
    assert row.ip and row.answered_at and row.document == doc.content

    # discordar: precisa de motivo; a gestão vê e pede de novo
    other_id = client.get("/signatures/mine", headers=other).json()["items"][0]["id"]
    assert client.post(f"/signatures/{other_id}/disagree", headers=other, json={"reason": "x"}).status_code == 422
    d = client.post(f"/signatures/{other_id}/disagree", headers=other, json={"reason": "Faltou a hora extra do dia 10"})
    assert d.json()["status"] == "disagreed" and d.json()["reason"] == "Faltou a hora extra do dia 10"
    st = client.get(f"/signatures?month={month}", headers=hr).json()
    assert st["counts"]["signed"] == 1 and st["counts"]["disagreed"] == 1 and st["can_request"] is True
    redo = client.post("/signatures/request", headers=hr, json={"month": month, "user_ids": [ids["other"]]}).json()
    assert redo["created"] == 1
    assert client.get("/signatures/mine", headers=other).json()["pending"] == 1

    # gestor: só a equipe, sem pedir nem cancelar
    team = client.get(f"/signatures?month={month}", headers=mgr).json()
    assert {r["user_id"] for r in team["rows"]} <= {ids["emp"], ids["mgr"]} and team["can_request"] is False
    assert client.post(f"/signatures/{sig_id}/cancel", headers=mgr, json={"note": "teste"}).status_code == 403

    # ZIP com as assinadas
    z = client.get(f"/signatures/signed.zip?month={month}", headers=hr)
    assert z.status_code == 200 and len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 1

    # reabrir o mês: o que está sem resposta cai; o assinado fica
    assert client.post(f"/closings/{month}/reopen", headers=hr).status_code == 200
    db.expire_all()
    by_status = {s.user_id: s.status for s in db.execute(select(MirrorSignature).where(
        MirrorSignature.month == month, MirrorSignature.status != "cancelled")).scalars()}
    assert by_status == {ids["emp"]: "signed"}
    assert client.get("/signatures/mine", headers=other).json()["pending"] == 0

    actions = {(a.entity, a.action) for a in db.execute(select(AuditLog)).scalars()}
    assert {("mirror_signature", "request"), ("mirror_signature", "sign"), ("mirror_signature", "sign_failed"),
            ("mirror_signature", "disagree"), ("mirror_signature", "export")} <= actions


def test_cancel_keeps_the_evidence(client, world, db):
    hr, emp = world["hr"], world["emp"]
    month = _last_month()
    assert client.post(f"/closings/{month}", headers=hr).status_code == 200
    client.post("/signatures/request", headers=hr, json={"month": month, "user_ids": [world["ids"]["emp"]]})
    sig_id = client.get("/signatures/mine", headers=emp).json()["items"][0]["id"]
    assert client.post(f"/signatures/{sig_id}/cancel", headers=hr, json={"note": "Folha errada"}).status_code == 200
    assert client.post(f"/signatures/{sig_id}/cancel", headers=hr, json={"note": "de novo"}).status_code == 409
    assert client.post(f"/signatures/{sig_id}/sign", headers=emp, json={"password": PASSWORD}).status_code == 409
    row = db.get(MirrorSignature, sig_id)
    db.refresh(row)
    assert row.status == "cancelled" and row.document and row.cancel_note == "Folha errada"
    assert client.get(f"/signatures/{sig_id}/pdf", headers=world["adminB"]).status_code == 404
