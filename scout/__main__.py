"""Command line: python -m scout <command>. See README for the full list."""
from __future__ import annotations

import argparse
import json
import sys

from .config import BRAND


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scout", description=f"{BRAND} command line")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create database, run migrations, seed tags/publishers, create admin")
    w = sub.add_parser("worker", help="run the scheduler (all jobs)")
    w.add_argument("--no-catch-up", action="store_true")
    s = sub.add_parser("serve", help="run the web app + REST API")
    s.add_argument("--port", type=int)
    s.add_argument("--host")
    j = sub.add_parser("job", help="run one job now")
    j.add_argument("name")
    sub.add_parser("jobs", help="list jobs and schedules")
    sub.add_parser("mcp", help="MCP server over stdio (for Claude Code)")
    sub.add_parser("doctor", help="check every data source with one live request")
    u = sub.add_parser("user", help="add a user")
    u.add_argument("username")
    u.add_argument("--role", default="member")
    u.add_argument("--password")
    k = sub.add_parser("apikey", help="create an API key for a user")
    k.add_argument("username")
    k.add_argument("name")
    x = sub.add_parser("xray", help="X-Ray an APK/XAPK path, a folder, or a package id (--source adb|apkpure)")
    x.add_argument("target")
    x.add_argument("--source", default="path", choices=["path", "adb", "apkpure"])
    x.add_argument("--dna", action="store_true", help="also run the full Game DNA extraction (slow, big)")
    c = sub.add_parser("cloud-run", help="run the due jobs for a time budget and exit (GitHub Actions, Docs/CLOUD.md)")
    c.add_argument("--budget", type=float, default=8.0, help="minutes for collection (lanes run in parallel)")
    c.add_argument("--analyze", type=float, default=2.0, help="minutes for analysis jobs afterwards")
    c.add_argument("--plan", action="store_true", help="only print which jobs are due")
    e = sub.add_parser("export-static", help="write the read-only website data (JSON) into a folder")
    e.add_argument("out")
    g = sub.add_parser("google-ads", help="read Google's Ads Transparency Center files (hundreds of GB, streamed) into a small file")
    g.add_argument("out")
    g.add_argument("--workers", type=int, default=4, help="reading processes")
    g.add_argument("--files", type=int, help="only the first N files, for a test")
    args = ap.parse_args(argv)

    if args.cmd == "init":
        from . import setup
        print(json.dumps(setup.init(), indent=2, default=str))
    elif args.cmd == "worker":
        from . import worker
        worker.main(catch_up=not args.no_catch_up)
    elif args.cmd == "serve":
        import uvicorn

        from . import config
        uvicorn.run("scout.api.main:app", host=args.host or config.HOST, port=args.port or config.PORT, log_level="info")
    elif args.cmd == "job":
        from . import health, setup
        from .jobs import JOBS, run_job
        from .worker import setup_logging
        if args.name not in JOBS:
            print("unknown job; see `python -m scout jobs`", file=sys.stderr)
            return 2
        setup_logging("cli")
        setup.init(quiet=True)
        health.install()
        print(json.dumps(run_job(args.name, "cli"), indent=2, default=str))
    elif args.cmd == "jobs":
        from .jobs import JOBS
        for name, jb in JOBS.items():
            print(f"{name:22} {jb.group:8} {jb.schedule}  {jb.desc}")
    elif args.cmd == "mcp":
        from . import mcp_server
        mcp_server.main()
    elif args.cmd == "doctor":
        from . import doctor
        ok = doctor.run()
        return 0 if ok else 1
    elif args.cmd == "user":
        import getpass

        from . import auth, setup
        setup.init(quiet=True)
        pw = args.password or getpass.getpass("password: ")
        print("user id", auth.create_user(args.username, pw, args.role))
    elif args.cmd == "apikey":
        from . import auth, db
        u = db.q1("SELECT id FROM users WHERE username=%s", (args.username,))
        if not u:
            print("no such user", file=sys.stderr)
            return 2
        print(auth.create_api_key(u["id"], args.name))
    elif args.cmd == "xray":
        from . import health, setup, xray
        setup.init(quiet=True)
        health.install()
        rid = xray.queue(args.target, args.source, dna=args.dna)
        print(json.dumps(xray.run(rid), indent=2, default=str))
    elif args.cmd == "cloud-run":
        from . import cloud, health, setup
        from .worker import setup_logging
        setup_logging("cloud")
        setup.init(quiet=True)
        if args.plan:
            print(json.dumps(cloud.plan(), indent=2))
            return 0
        health.install()
        cloud.reset_interrupted()
        print(json.dumps(cloud.run(args.budget, args.analyze), indent=2, default=str))
    elif args.cmd == "export-static":
        from . import setup, static_export
        setup.init(quiet=True)
        print(json.dumps(static_export.export(args.out), indent=2, default=str))
    elif args.cmd == "google-ads":
        import logging

        from .sources import google_ads
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        print(json.dumps(google_ads.scan(args.out, args.workers, args.files), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
