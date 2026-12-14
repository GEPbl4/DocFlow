from __future__ import annotations

import os
import socket
import threading
import webbrowser

from waitress import serve

from app import create_app


app = create_app()


def choose_port(host: str, preferred_port: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, preferred_port))
            return preferred_port
        except OSError:
            sock.bind((host, 0))
            return sock.getsockname()[1]


def open_browser_later(url: str) -> None:
    def _open() -> None:
        webbrowser.open(url)

    timer = threading.Timer(1.2, _open)
    timer.daemon = True
    timer.start()


if __name__ == "__main__":
    host = os.getenv("DOCFLOW_HOST", "127.0.0.1")
    preferred_port = int(os.getenv("DOCFLOW_PORT", "8000"))
    port = choose_port(host, preferred_port)
    browser_host = "127.0.0.1" if host == "0.0.0.0" else host
    app_url = f"http://{browser_host}:{port}"

    print(f"DocFlow запущен: {app_url}")
    print("Окно консоли должно оставаться открытым, пока вы работаете с приложением.")
    open_browser_later(app_url)
    serve(app, host=host, port=port, threads=6)
