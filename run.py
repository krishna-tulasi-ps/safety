"""SafePath launcher: starts backend + frontend and opens the browser.

Usage (from the safepath folder):
    .venv\\Scripts\\python.exe run.py            # web mode
    .venv\\Scripts\\python.exe run.py --port 8010
    .venv\\Scripts\\python.exe run.py cli route --from "12.9784,77.6408" --to "12.9719,77.6412" --time 22:30 --alpha 3
"""

import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def pick_port(start: int) -> int:
    for p in range(start, start + 20):
        if port_free(p):
            return p
    raise SystemExit("No free port found.")


def open_when_ready(url: str, port: int) -> None:
    for _ in range(120):  # wait up to ~60s (first run may build the graph)
        if not port_free(port):
            webbrowser.open(url)
            print(f"\n>>> SafePath is running at {url}  (Ctrl+C to stop)\n")
            return
        time.sleep(0.5)


def main() -> None:
    args = sys.argv[1:]

    # CLI mode: pass everything through to backend/cli.py
    if args and args[0] == "cli":
        sys.exit(subprocess.call([sys.executable, "cli.py", *args[1:]], cwd=BACKEND))

    port = 8000
    if "--port" in args:
        port = int(args[args.index("--port") + 1])
    port = pick_port(port)
    url = f"http://127.0.0.1:{port}"

    threading.Thread(target=open_when_ready, args=(url, port), daemon=True).start()

    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND) + os.pathsep + env.get("PYTHONPATH", "")
    try:
        subprocess.call(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=BACKEND,
            env=env,
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
