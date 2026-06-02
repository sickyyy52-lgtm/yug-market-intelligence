"""Run a local Redis-compatible dev server on 127.0.0.1:6379."""
from __future__ import annotations

from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
SITE_PACKAGES = ROOT / ".venv-win" / "Lib" / "site-packages"

if str(SITE_PACKAGES) not in sys.path:
    sys.path.insert(0, str(SITE_PACKAGES))

from fakeredis import TcpFakeServer  # noqa: E402


def main() -> None:
    server = TcpFakeServer(("127.0.0.1", 6379))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
