"""CLI entrypoint launching ContextForge (Parts A+B+C + Integrated Web UI)."""

from __future__ import annotations

import argparse
import os

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Run integrated ContextForge server (Parts A+B+C + UI)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--demo-bootstrap",
        action="store_true",
        default=True,
        help="Enable opt-in /v1/demo/bootstrap for immediate Web UI connection",
    )
    parser.add_argument(
        "--no-demo-bootstrap",
        dest="demo_bootstrap",
        action="store_false",
        help="Disable demo bootstrap endpoint (strict RBAC token mode)",
    )
    args = parser.parse_args()

    if args.demo_bootstrap:
        os.environ.setdefault("CONTEXTFORGE_ENABLE_DEMO_BOOTSTRAP", "true")

    uvicorn.run(
        "contextforge.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
    )


if __name__ == "__main__":
    main()
