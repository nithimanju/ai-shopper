"""Serve the real FreshCart on a free local port for browser tests. Test-side only: agent code never calls /mock."""

import socket
import sys
import threading
from pathlib import Path

import requests
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shop.app import app  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ShopServer:
    def __init__(self):
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self._server = make_server("127.0.0.1", self.port, app, threaded=True)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "ShopServer":
        self._thread.start()
        self.reset()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()

    # test-side helpers (the user's side: SMS inbox, scanning the QR)
    def reset(self, **chaos) -> None:
        requests.post(f"{self.url}/mock/reset").raise_for_status()
        if chaos:
            requests.post(f"{self.url}/mock/chaos", json=chaos).raise_for_status()

    def latest_otp(self, phone: str) -> str:
        return requests.get(f"{self.url}/mock/sms", params={"phone": phone}).json()[-1]["code"]

    def orders(self) -> list:
        return requests.get(f"{self.url}/mock/orders").json()
