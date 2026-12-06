"""Entry point of the standalone app: `garage-server serve --port N [--data DIR]`.

The Tauri window starts this program (a PyInstaller executable) on a free port and shows http://127.0.0.1:N/.
The server only listens on this machine. The data folder (Dropbox `Garage_Cedric`) is a per-machine setting kept by
`garage.config`; `--data` overrides it for one run. A guard stops the server when the window disappears.
"""

import argparse
import os
import signal
import sys
import threading
import time
from pathlib import Path


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch_parent(interval: float = 1.0) -> None:
    """SIGTERM ourselves when the app (GARAGE_PARENT_PID) or our launcher process is gone."""
    parent = os.getppid()
    try:
        app_pid = int(os.environ.get("GARAGE_PARENT_PID", "0"))
    except ValueError:
        app_pid = 0
    watched = {p for p in (parent, app_pid) if p > 1}
    while watched:
        time.sleep(interval)
        if (parent > 1 and os.getppid() != parent) or not all(_alive(p) for p in watched):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(10)
            os._exit(0)  # the server did not stop in time


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="start the local server")
    serve.add_argument("--port", type=int, required=True)
    serve.add_argument("--data", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.data:
        os.environ["GARAGE_DATA"] = str(args.data)
    threading.Thread(target=watch_parent, daemon=True).start()
    import uvicorn  # imported late: the environment above must be set before the app reads it

    from garage.web.app import app

    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
