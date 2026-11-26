"""Entry point: `leontv serve` (API + UI + scheduler), `leontv admin-token`, `leontv sync-providers`."""

from __future__ import annotations

import argparse
import os


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="leontv", description="Leon TV Source Architect")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run API, UI and scheduler")
    s.add_argument("--host", default=os.environ.get("LEONTV_HOST", "0.0.0.0"))
    s.add_argument("--port", type=int, default=int(os.environ.get("LEONTV_PORT", "30470")))
    sub.add_parser("admin-token", help="print the admin token (creates it on first run)")
    args = ap.parse_args(argv)

    from .config import ensure_admin_token, get_settings

    settings = get_settings()
    settings.ensure_dirs()
    if args.cmd == "admin-token":
        print(ensure_admin_token(settings))
        return
    import uvicorn

    from .main import create_app

    uvicorn.run(create_app(settings), host=args.host, port=args.port, proxy_headers=True, log_config=None)


if __name__ == "__main__":
    main()
