"""``tinycua-server``: serve the TinyCUA API and web UI with uvicorn."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from tinycua_backend.app import create_app


def main(argv: list[str] | None = None) -> None:
    """Parse arguments and serve (loopback by default; there is no auth).

    Args:
        argv: Command-line arguments (default ``sys.argv[1:]``).
    """
    parser = argparse.ArgumentParser(prog="tinycua-server", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=48765)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="default: $TINYCUA_DATA_DIR or ~/.local/share/tinycua",
    )
    args = parser.parse_args(argv)
    uvicorn.run(create_app(args.data_dir), host=args.host, port=args.port)
