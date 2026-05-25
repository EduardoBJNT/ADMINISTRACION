import os
from pathlib import Path

from app import app
from werkzeug.serving import make_server


BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / ".logs"
PID_FILE = Path(os.getenv("PID_FILE", LOG_DIR / "cxp.pid"))


def main() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5070"))

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    server = make_server(host, port, app, threaded=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    server.serve_forever()


if __name__ == "__main__":
    main()
