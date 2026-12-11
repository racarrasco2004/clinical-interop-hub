"""Receptor de mensajes HL7 v2 por red (protocolo MLLP).

Los sistemas hospitalarios reales no "pegan" mensajes: los envían por una conexión TCP.
MLLP es el sobre más usado: cada mensaje va entre dos marcas especiales, y el receptor
responde con un ACK (acuse de recibo) que dice si lo aceptó o no.

    <0x0B> MSH|^~\\&|LAB|CLINICA|HUB|... mensaje ... <0x1C><0x0D>

Códigos del ACK (campo MSA-1):
    AA = aceptado           AE = error interno (el emisor puede reintentar)
    AR = rechazado          (mensaje inválido; reenviarlo igual no sirve)

Uso desde la terminal (simula a un sistema externo):
    python -m app.mllp send samples/hl7/oru_r01.hl7 --port 2575
"""
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

START, END, CR = b"\x0b", b"\x1c", b"\r"
MAX_FRAME = 1_000_000          # 1 MB por mensaje: protege contra envíos gigantes
IDLE_TIMEOUT = 60              # segundos sin datos antes de cerrar la conexión
DEFAULT_PORT = 2575            # puerto habitual de HL7/MLLP
LOG_SIZE = 50


class MLLPError(Exception):
    """Problema de formato o de conexión MLLP."""


# ---------- Formato del sobre MLLP ----------
def frame(text: str) -> bytes:
    """Envuelve un mensaje HL7 en el sobre MLLP (los segmentos se separan con \\r)."""
    text = text.strip().replace("\r\n", "\r").replace("\n", "\r")
    return START + text.encode("utf-8") + END + CR


class FrameReader:
    """Junta los pedazos de datos que llegan por la red y entrega mensajes completos."""

    def __init__(self) -> None:
        self.buffer = b""

    def feed(self, data: bytes) -> list[str]:
        self.buffer += data
        messages: list[str] = []
        while True:
            start = self.buffer.find(START)
            if start < 0:
                self.buffer = b""                     # basura sin inicio: se descarta
                break
            end = self.buffer.find(END + CR, start)
            if end < 0:
                self.buffer = self.buffer[start:]     # falta el final: esperar más datos
                break
            messages.append(self.buffer[start + 1:end].decode("utf-8", errors="replace"))
            self.buffer = self.buffer[end + 2:]
        if len(self.buffer) > MAX_FRAME:
            raise MLLPError("Mensaje demasiado grande")
        return messages


# ---------- Lectura básica de la cabecera (MSH) y construcción del ACK ----------
def msh_info(text: str) -> dict[str, str]:
    """Saca de la línea MSH quién envía, el tipo de mensaje y su número de control."""
    line = next((l for l in text.replace("\r\n", "\r").replace("\n", "\r").split("\r") if l.startswith("MSH")), "")
    if len(line) < 4:
        return {"sep": "|", "app": "", "fac": "", "rapp": "", "rfac": "", "type": "", "trigger": "", "control_id": ""}
    sep = line[3]
    f = line.split(sep)

    def field(n: int) -> str:                          # MSH-n (MSH-1 es el separador mismo)
        return f[n - 1] if n >= 3 and n - 1 < len(f) else ""

    kind = field(9).split("^")
    return {"sep": sep, "app": field(3), "fac": field(4), "rapp": field(5), "rfac": field(6),
            "type": kind[0], "trigger": kind[1] if len(kind) > 1 else "", "control_id": field(10)}


def _safe(text: str) -> str:
    """Quita los caracteres que romperían el formato HL7 dentro de un texto libre."""
    for ch in "|^&~\\\r\n":
        text = text.replace(ch, " ")
    return " ".join(text.split())[:200]


def build_ack(text: str, code: str, error: Optional[str] = None) -> str:
    """Arma la respuesta ACK: invierte emisor y receptor y repite el número de control."""
    i = msh_info(text)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    trigger = i["trigger"]
    msh = "|".join(["MSH", "^~\\&", i["rapp"] or "HUB", i["rfac"] or "INTEROP", i["app"], i["fac"], stamp, "",
                    "ACK" + (f"^{trigger}" if trigger else ""), uuid.uuid4().hex[:12].upper(), "P", "2.5"])
    msa = "|".join(["MSA", code, i["control_id"], _safe(error) if error else ""])
    return "\r".join([msh, msa])


def ack_code(ack: str) -> str:
    for line in ack.replace("\r\n", "\r").replace("\n", "\r").split("\r"):
        if line.startswith("MSA"):
            parts = line.split("|")
            return parts[1] if len(parts) > 1 else ""
    return ""


# ---------- Receptor ----------
class Receiver:
    """Servidor TCP que recibe mensajes, los pasa a `handler` y responde con un ACK.

    `handler(texto)` guarda el mensaje y devuelve un dict (con "counts").
    Si lanza ValueError el mensaje se rechaza (AR); con cualquier otro error, AE.
    """

    def __init__(self, handler: Callable[[str], dict[str, Any]], host: str = "127.0.0.1", port: int = DEFAULT_PORT):
        self.handler, self.host, self.port = handler, host, port
        self.server: Optional[asyncio.base_events.Server] = None
        self.error: Optional[str] = None
        self.log: deque[dict[str, Any]] = deque(maxlen=LOG_SIZE)
        self.stats = {"received": 0, "accepted": 0, "rejected": 0, "errors": 0}

    @property
    def running(self) -> bool:
        return self.server is not None and self.server.is_serving()

    async def start(self) -> None:
        try:
            self.server = await asyncio.start_server(self._client, self.host, self.port)
            self.port = self.server.sockets[0].getsockname()[1]     # útil cuando port = 0 (elige uno libre)
            self.error = None
        except OSError as exc:
            self.server, self.error = None, f"No se pudo abrir el puerto {self.port}: {exc.strerror or exc}"

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    def status(self) -> dict[str, Any]:
        return {"running": self.running, "host": self.host, "port": self.port, "error": self.error, "stats": dict(self.stats)}

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = "{}:{}".format(*(writer.get_extra_info("peername") or ("?", "?"))[:2])
        frames = FrameReader()
        try:
            while True:
                data = await asyncio.wait_for(reader.read(65536), IDLE_TIMEOUT)
                if not data:
                    break
                for text in frames.feed(data):
                    writer.write(frame(await self._process(text, peer)))
                    await writer.drain()
        except (asyncio.TimeoutError, ConnectionError, MLLPError):
            pass
        finally:
            writer.close()

    async def _process(self, text: str, peer: str) -> str:
        info = msh_info(text)
        self.stats["received"] += 1
        counts: dict[str, int] = {}
        detail: Optional[str] = None
        try:
            result = await asyncio.to_thread(self.handler, text)
            code, counts = "AA", result.get("counts", {})
            self.stats["accepted"] += 1
        except ValueError as exc:
            code, detail = "AR", str(exc)
            self.stats["rejected"] += 1
        except Exception:                                   # error interno: no se muestran detalles
            code, detail = "AE", "Error interno del receptor"
            self.stats["errors"] += 1
        ack = build_ack(text, code, detail)
        self.log.appendleft({
            "time": datetime.now().isoformat(timespec="seconds"), "peer": peer,
            "type": f"{info['type']}^{info['trigger']}" if info["trigger"] else info["type"] or "?",
            "control_id": info["control_id"], "code": code, "detail": detail, "counts": counts,
        })
        return ack


# ---------- Cliente (simula un sistema externo) ----------
def send_message(host: str, port: int, text: str, timeout: float = 10) -> str:
    """Envía un mensaje por MLLP y devuelve el ACK recibido."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(frame(text))
            frames = FrameReader()
            while True:
                data = sock.recv(65536)
                if not data:
                    raise MLLPError("La conexión se cerró sin enviar el ACK")
                messages = frames.feed(data)
                if messages:
                    return messages[0]
    except OSError as exc:
        raise MLLPError(f"No se pudo conectar a {host}:{port} ({exc.strerror or exc})") from exc


def settings() -> dict[str, Any]:
    """Configuración por variables de entorno (MLLP_ENABLED=0 lo apaga)."""
    return {
        "enabled": os.environ.get("MLLP_ENABLED", "1") != "0",
        "host": os.environ.get("MLLP_HOST", "127.0.0.1"),
        "port": int(os.environ.get("MLLP_PORT", DEFAULT_PORT)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Envía un mensaje HL7 v2 al hub por MLLP")
    sub = parser.add_subparsers(dest="cmd", required=True)
    send = sub.add_parser("send", help="enviar un archivo .hl7")
    send.add_argument("file")
    send.add_argument("--host", default="127.0.0.1")
    send.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    ack = send_message(args.host, args.port, Path(args.file).read_text(encoding="utf-8"))
    print(ack.replace("\r", "\n"))
    print("\nResultado:", {"AA": "ACEPTADO ✔", "AR": "RECHAZADO ✘", "AE": "ERROR INTERNO ✘"}.get(ack_code(ack), "?"))


if __name__ == "__main__":
    main()
