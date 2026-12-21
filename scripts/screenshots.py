"""Take the README screenshots from a running Ladlarr.

    pip install -e ".[screenshots]" && python -m playwright install chromium
    LADLARR_SHOT_USER=... LADLARR_SHOT_PASSWORD=... \
        python scripts/screenshots.py --url http://127.0.0.1:5252

The instance should have at least one indexer synced, a host configured and a
recipe or two sent, so every page has something on it. Credentials come from
the environment so they never end up in shell history or the repository.
"""
from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from playwright.async_api import Page, async_playwright

ROOT = Path(__file__).resolve().parent.parent


async def settle(page: Page) -> None:
    # Let fonts and images finish before shooting.
    await page.wait_for_load_state("networkidle")
    await page.evaluate("document.fonts.ready")
    await page.wait_for_timeout(600)


async def wait_for_search(page: Page) -> None:
    await page.wait_for_selector(".recipe-card", timeout=300_000)
    # The results keep growing while any indexer is still fetching.
    await page.wait_for_function(
        "() => document.querySelectorAll('.prog').length > 0 &&"
        " [...document.querySelectorAll('.prog')].every(e => /\\b(done|error|blocked)\\b/.test(e.className))",
        timeout=600_000, polling=1000
    )


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:5252")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    ap.add_argument("--query", default="chicken thighs")
    ap.add_argument("--max-total", default="60", help="the 'ready in' filter shown on the search shot")
    ap.add_argument("--theme", default="dark", choices=["dark", "light"])
    ap.add_argument("--part-query", default="dough", help="the search shown on the Components shot")
    ap.add_argument("--only", nargs="*", help="take only these shots (e.g. components component)")
    args = ap.parse_args()
    user, password = os.environ.get("LADLARR_SHOT_USER"), os.environ.get("LADLARR_SHOT_PASSWORD")
    if not (user and password):
        ap.error("set LADLARR_SHOT_USER and LADLARR_SHOT_PASSWORD")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.url.rstrip("/")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1,
                                        color_scheme=args.theme)
        page = await ctx.new_page()
        res = await page.request.post(f"{base}/api/v1/auth/login", data={"username": user, "password": password})
        if not res.ok:
            raise SystemExit(f"login failed: {res.status} {await res.text()}")

        def want(name: str) -> bool:
            return not args.only or name in args.only

        if want("search") or want("preview"):
            q = args.query.replace(" ", "+")
            await page.goto(f"{base}/search?q={q}&maxTotal={args.max_total}")
            await wait_for_search(page)
            await settle(page)
            await page.screenshot(path=out / "search.png")
            print("search.png")

            await page.locator(".recipe-card").first.click()
            await page.wait_for_selector(".modal")
            await settle(page)
            await page.screenshot(path=out / "preview.png")
            print("preview.png")

        if want("components") or want("component"):
            # The parts index lists what is already read; no site search here.
            await page.goto(f"{base}/components?q={args.part_query.replace(' ', '+')}")
            await page.wait_for_selector(".component-table")
            await settle(page)
            await page.screenshot(path=out / "components.png")
            print("components.png")

            await page.locator(".component-table tbody tr").first.click()
            await page.wait_for_selector(".component-detail")
            await settle(page)
            await page.screenshot(path=out / "component.png")
            print("component.png")

        for name, path in [("activity", "/activity"), ("indexers", "/settings/indexers"),
                           ("kitchen", "/settings/kitchen"), ("hosts", "/settings/hosts")]:
            if not want(name):
                continue
            await page.goto(base + path)
            await settle(page)
            await page.screenshot(path=out / f"{name}.png")
            print(f"{name}.png")
        await browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
