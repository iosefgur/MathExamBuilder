"""CLI: python -m mathexam <command>"""

from __future__ import annotations

import argparse
import json
import sys


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mathexam")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="apply pending database migrations")
    sub.add_parser("health", help="print a JSON health report")
    sub.add_parser("pull-model", help="download the embedding model into Ollama")
    sub.add_parser("worker", help="apply migrations, then run the ingestion job worker (container main process)")
    sub.add_parser("progress", help="one-screen extraction progress report")
    p_scan = sub.add_parser("scan", help="dry run on a source, synchronously: counts only, no changes")
    p_scan.add_argument("source")
    p_ing = sub.add_parser("ingest", help="ingest a source synchronously (register + stage)")
    p_ing.add_argument("source")
    p_ing.add_argument("--retry-failed", action="store_true")
    p_ex = sub.add_parser("extract", help="extract exercises from staged files (phase 2)")
    p_ex.add_argument("--file-id", type=int, action="append", help="specific file id(s); default: all staged")
    p_ex.add_argument("--limit", type=int)
    p_ex.add_argument("--route", choices=["auto", "native", "vision"], default="auto")
    p_ex.add_argument("--force", action="store_true", help="replace exercises even if some are approved")
    p_idx = sub.add_parser("index", help="retag, embed and near-duplicate-check stored exercises (phase 3)")
    p_idx.add_argument("--file-id", type=int)
    p_idx.add_argument("--force", action="store_true", help="rebuild vectors that already exist")
    p_idx.add_argument("--no-retag", action="store_true")
    args = parser.parse_args(argv)

    if args.cmd == "migrate":
        from mathexam.db.migrate import migrate
        applied = migrate()
        print("applied:", ", ".join(applied) if applied else "nothing (up to date)")
    elif args.cmd == "health":
        from mathexam.health import health
        _print(health())
    elif args.cmd == "pull-model":
        from mathexam import embeddings
        embeddings.pull_model()
        print("model ready:", embeddings.model_available())
    elif args.cmd == "worker":
        from mathexam.db.migrate import migrate
        from mathexam.ingest.jobs import worker
        print("migrations applied:", migrate() or "none", flush=True)
        worker()
    elif args.cmd == "progress":
        from mathexam.progress import report
        print(report())
    elif args.cmd == "scan":
        from mathexam.ingest.pipeline import run
        _print(run(args.source, dry_run=True))
    elif args.cmd == "ingest":
        from mathexam.ingest.pipeline import run
        _print(run(args.source, retry_failed=args.retry_failed))
    elif args.cmd == "index":
        from mathexam.index import index_exercises
        _print(index_exercises(file_id=args.file_id, force=args.force, do_retag=not args.no_retag))
    elif args.cmd == "extract":
        import logging

        from mathexam.extract.run import extract_file, process_staged
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        for noisy in ("httpx", "google_genai"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        if args.file_id and (args.route != "auto" or args.force):
            _print([extract_file(i, route=args.route, force=args.force) for i in args.file_id])
        else:
            _print(process_staged(limit=args.limit, file_ids=args.file_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
