"""Command line: ``ladlarr serve`` (default) and ``ladlarr check-indexer``."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from .config import Settings


def _serve(settings: Settings) -> int:
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(settings), host=settings.bind_address, port=settings.port, log_level=settings.log_level,
                proxy_headers=True, forwarded_allow_ips="*")
    return 0


async def _check(settings: Settings, ids: list[str], sample: int, query: str) -> int:
    from .core import Core
    from .indexers.check import check

    core = Core(settings)
    failed = False
    try:
        targets = [i for i in core.indexers(enabled_only=False) if not ids or i.definition.id in ids]
        unknown = set(ids) - {i.definition.id for i in targets}
        if unknown:
            print(f"Unknown indexer(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 2
        for indexer in targets:
            d = indexer.definition
            print(f"\n== {d.name} ({d.id}) — {d.search.strategy} search, {indexer.rate:g}s between requests")
            report = await check(indexer, sample, query)
            print(f"   sampled {len(report.sampled)} links: {report.recipes} recipes, {len(report.not_recipe)} not recipes, "
                  f"{len(report.errors)} errors, {report.paywalled} paywalled, "
                  f"{report.detected_equipment} with detected equipment")
            keys = sorted(set(d.fields) | set(d.partial_fields) | set(report.counts))
            for key in keys:
                mark = "declared" if key in d.fields else ("partial " if key in d.partial_fields else "        ")
                print(f"   {mark}  {key:<22} {report.counts.get(key, 0):>3}/{report.recipes}")
            failing, suggest = report.problems(d.fields, d.partial_fields)
            for key in failing:
                print(f"   FAIL  {key} is declared but present in only {report.share(key):.0%} of recipes")
            for key in suggest:
                where = "fields" if report.share(key) >= 0.8 else "partial_fields"
                print(f"   note  {key} is present in {report.share(key):.0%} of recipes; consider adding it to {where}")
            for err in report.errors:
                print(f"   error {err}")
            for url in report.not_recipe:
                print(f"   no recipe data: {url}")
            if failing or report.recipes == 0:
                failed = True
    finally:
        await core.close()
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ladlarr")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="run the web app (default)")
    chk = sub.add_parser("check-indexer", help="sample real recipes and verify a definition's declared fields")
    chk.add_argument("ids", nargs="*", help="definition ids (default: all)")
    chk.add_argument("--sample", type=int, default=8)
    chk.add_argument("--query", default="", help="search text (default: random catalogue sample / 'chicken')")
    chk.add_argument("--definitions", type=Path, help="extra directory of definition files to load")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.command == "check-indexer":
        # A scratch database: checking must not touch a real install's data.
        with tempfile.TemporaryDirectory(prefix="ladlarr-check-") as tmp:
            scratch = replace(settings, data_dir=Path(tmp))
            if args.definitions:
                (Path(tmp) / "definitions").symlink_to(args.definitions.resolve())
            return asyncio.run(_check(scratch, args.ids, args.sample, args.query))
    return _serve(settings)


if __name__ == "__main__":
    sys.exit(main())
