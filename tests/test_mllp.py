"""Tests del receptor MLLP (HL7 por la red)."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import main, mllp

ADT = open("samples/hl7/adt_a01.hl7", encoding="utf-8").read()
ORU = open("samples/hl7/oru_r01.hl7", encoding="utf-8").read()


# ---------- piezas puras ----------
def test_frame_wraps_message():
    data = mllp.frame("MSH|^~\\&|A\nPID|1")
    assert data[0] == 0x0B and data[-2:] == b"\x1c\x0d"
    assert b"\r" in data[1:-2] and b"\n" not in data


def test_frame_reader_handles_fragments_and_multiple():
    reader = mllp.FrameReader()
    blob = mllp.frame("MSH|1") + mllp.frame("MSH|2")
    out = reader.feed(blob[:5]) + reader.feed(blob[5:])
    assert out == ["MSH|1", "MSH|2"]


def test_frame_reader_discards_garbage_and_limits_size():
    reader = mllp.FrameReader()
    assert reader.feed(b"basura sin inicio") == []
    with pytest.raises(mllp.MLLPError):
        reader.feed(b"\x0b" + b"x" * (mllp.MAX_FRAME + 1))


def test_msh_info_and_ack():
    info = mllp.msh_info(ADT)
    assert info["type"] == "ADT" and info["control_id"]
    ack = mllp.build_ack(ADT, "AR", "motivo")
    assert mllp.ack_code(ack) == "AR" and info["control_id"] in ack and "motivo" in ack


# ---------- servidor real en un puerto libre ----------
def _roundtrip(handler, text):
    async def run():
        rec = mllp.Receiver(handler, port=0)
        await rec.start()
        try:
            ack = await asyncio.to_thread(mllp.send_message, "127.0.0.1", rec.port, text)
        finally:
            await rec.stop()
        return rec, ack
    return asyncio.run(run())


def test_receiver_saves_message_and_replies_aa(client):
    rec, ack = _roundtrip(main.mllp_handler, ADT)
    assert mllp.ack_code(ack) == "AA"
    assert rec.stats["accepted"] == 1 and rec.log[0]["counts"]["Patient"] == 1
    assert client.get("/hub/status").json()["counts"]["Patient"] == 1


def test_receiver_rejects_invalid_with_ar(client):
    rec, ack = _roundtrip(main.mllp_handler, "hola")
    assert mllp.ack_code(ack) == "AR" and rec.stats["rejected"] == 1
    assert client.get("/hub/status").json()["total"] == 0


def test_receiver_rejects_unsupported_type(client):
    orm = ADT.replace("ADT^A01", "ORM^O01")
    _, ack = _roundtrip(main.mllp_handler, orm)
    assert mllp.ack_code(ack) == "AR"


def test_receiver_internal_error_replies_ae_without_details():
    def boom(_):
        raise RuntimeError("secreto interno")
    rec, ack = _roundtrip(boom, ADT)
    assert mllp.ack_code(ack) == "AE" and "secreto" not in ack and rec.stats["errors"] == 1


# ---------- endpoints ----------
def test_endpoints_when_receiver_disabled(client):
    assert client.get("/mllp/status").json()["running"] is False
    assert client.get("/mllp/log").json()["messages"] == []
    assert client.post("/mllp/send-test", content=ADT).status_code == 503
    assert client.post("/mllp/send-test", content="").status_code == 400


def test_endpoints_with_receiver_running(monkeypatch):
    monkeypatch.setenv("MLLP_ENABLED", "1")
    monkeypatch.setenv("MLLP_PORT", "0")
    with TestClient(main.app) as c:
        assert c.get("/mllp/status").json()["running"] is True
        r = c.post("/mllp/send-test", content=ADT).json()
        assert r["code"] == "AA"
        assert c.post("/mllp/send-test", content=ORU).json()["code"] == "AA"
        log = c.get("/mllp/log").json()["messages"]
        assert [m["type"] for m in log] == ["ORU^R01", "ADT^A01"]
        assert c.get("/hub/status").json()["counts"]["Patient"] == 1   # mismo paciente reutilizado
