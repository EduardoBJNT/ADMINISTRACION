import os

from app import app


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5070"))
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
