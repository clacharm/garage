"""PyInstaller entry point: the `garage-server` program started by the Tauri window."""

import multiprocessing
import sys

from garage.desktop import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
