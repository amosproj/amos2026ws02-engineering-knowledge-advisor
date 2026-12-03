"""Loads a seed knowledge file onto an uploaded machine. See README "Seed knowledge"."""

# A command-line tool: the summary is its output for the user, so it is printed, not logged.

import argparse
import sys
from pathlib import Path

import httpx2

from seed_loader.loader import LoadResult, SeedError, load, read_seed

DEFAULT_API_URL: str = "http://localhost:8080/api"  # Docker Compose, via web proxy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m seed_loader", description=__doc__)
    parser.add_argument("seed", type=Path, help="seed file, eka-seed-knowledge/v1")
    parser.add_argument(
        "--machine",
        help="identifier or name of the uploaded machine (default: from the seed file)",
    )
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="API base URL")
    parser.add_argument(
        "--dry-run", action="store_true", help="check and print, post nothing"
    )
    args: argparse.Namespace = parser.parse_args(argv)

    try:
        with httpx2.Client(base_url=args.api_url, timeout=30) as client:
            result: LoadResult = load(
                client, read_seed(args.seed), args.machine, args.dry_run
            )
    except (SeedError, httpx2.HTTPError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    would: str = "would be " if args.dry_run else ""
    print(
        f"{would}posted {len(result.posted)}, "
        f"{would}linked to instances {len(result.linked)}, "
        f"skipped {len(result.skipped)} already there, failed {len(result.failed)}"
    )
    for failure in result.failed:
        print(f"  failed {failure.seed_id}: {failure.reason}", file=sys.stderr)
    for warning in result.warnings:
        print(f"  warning {warning}")
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
