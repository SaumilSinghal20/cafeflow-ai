"""CafeFlow AI entrypoint — Flask backend (Phase B1/B2).

Local:      .venv/bin/python app.py [--port 8000]
Production: gunicorn app:app --bind 0.0.0.0:$PORT (see render.yaml)
Demo owner login (fictional cafe): owner / cafeflow-demo
Architecture + rationale: FLASK_BACKEND.md
"""
import argparse
import os

from cafeflow import create_app

app = create_app()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    print(f"CafeFlow AI (Flask) running at http://127.0.0.1:{args.port}")
    print("Owner demo login: owner / cafeflow-demo")
    app.run(host="0.0.0.0", port=args.port)
