"""Run the StudyOps MCP server: ``python -m studyops_mcp`` (stdio) or ``--transport streamable-http``."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .server import build_server


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="studyops-mcp", description=__doc__)
    ap.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    ap.add_argument("--data-dir", default=os.environ.get("STUDYOPS_DATA", str(Path.home() / ".studyops")))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)
    server = build_server(args.data_dir)
    if args.transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
