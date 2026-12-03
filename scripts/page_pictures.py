"""Pictures of the dashboard pages as they look now, at 1920 by 1080.

    python scripts/page_pictures.py http://localhost:5173 some/folder

Needs Playwright once: pip install playwright && playwright install chromium
"""

import sys
import time
from pathlib import Path

PAGES = {"vest": "/vest", "vest_check": "/vest/check", "pitch": "/vest/pitch", "field_test": "/vest/field",
         "sessions": "/vest/sessions", "injury_risk": "/vest/risk", "live_match": "/live", "squad": "/squad"}


def main() -> int:
    base, out = sys.argv[1].rstrip("/"), Path(sys.argv[2])
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is not installed: pip install playwright, then playwright install chromium", file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        for name, path in PAGES.items():
            try:
                page.goto(base + path, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(3500)          # readings and the map need a moment
                page.screenshot(path=str(out / f"page_{name}_{stamp}.png"))
                print(f"page_{name}_{stamp}.png")
            except Exception as exc:
                print(f"{name}: {str(exc).splitlines()[0]}", file=sys.stderr)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
