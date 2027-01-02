#!/usr/bin/env python3
"""Take screenshots of finished pages and measure what the eye misses.

  python look.py out/moodboard.html out/proof/*.html --to shots/

Per page: phone and desktop width, both colour modes for proofs, text at 200%, sideways scrolling, small touch targets.
Needs Playwright with a Chromium or Chrome (pip install playwright); without it, open the pages yourself and say what you could not check.
"""
import argparse
import shutil
import sys
from pathlib import Path

MEASURE = """() => {
  const out = [], W = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > W + 1) out.push('scrolls sideways: content is ' + document.documentElement.scrollWidth + ' px wide');
  for (const x of document.querySelectorAll('button, a, input, select, textarea, summary, [role=button]')) {
    const r = (x.closest('label') || x).getBoundingClientRect(), s = getComputedStyle(x);
    if (r.width && s.visibility !== 'hidden' && !(x.tagName === 'A' && s.display === 'inline') && (r.width < 44 || r.height < 44))
      out.push('touch target ' + Math.round(r.width) + ' x ' + Math.round(r.height) + ': ' + (x.textContent.trim() || x.getAttribute('aria-label') || x.name || x.tagName).slice(0, 40));
  }
  for (const x of document.querySelectorAll('body *')) {
    if (x.children.length || !x.textContent.trim()) continue;
    const s = getComputedStyle(x);
    if (x.clientWidth > 2 && s.clipPath === 'none' && s.overflow !== 'visible' && x.scrollWidth > x.clientWidth + 1) out.push('text cut off: ' + x.textContent.trim().slice(0, 40));
  }
  return [...new Set(out)].slice(0, 12);
}"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pages", type=Path, nargs="+")
    parser.add_argument("--to", type=Path, default=Path("shots"))
    parser.add_argument("--widths", default="390,1280", help="for an app: 360,390")
    args = parser.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("error: Playwright is not installed (pip install playwright)", file=sys.stderr)
        return 1
    args.to.mkdir(parents=True, exist_ok=True)
    chrome = next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "chrome"))), None)
    with sync_playwright() as p:
        browser = p.chromium.launch(**({"executable_path": chrome, "args": ["--no-sandbox"]} if chrome else {}))
        for path in args.pages:
            board = path.name == "moodboard.html"
            for width in (int(w) for w in args.widths.split(",")):
                for mode, zoom in [(None, 1)] if board else [("light", 1), ("dark", 1), (None, 2)]:
                    page = browser.new_page(viewport={"width": width, "height": 844})
                    page.goto(path.resolve().as_uri())
                    page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
                    if mode:
                        page.evaluate("m => document.documentElement.dataset.theme = m", mode)
                    if zoom > 1:
                        page.evaluate("document.documentElement.style.fontSize = '200%'")
                    height = page.evaluate("document.documentElement.scrollHeight")
                    if board:  # embedded pages are only painted when they are inside the window
                        page.set_viewport_size({"width": width, "height": min(height, 16000)})
                    page.wait_for_timeout(400)
                    name = f"{path.stem}-{width}{'-' + mode if mode else ''}{'-text200' if zoom > 1 else ''}.png"
                    page.screenshot(path=str(args.to / name), full_page=True)
                    found = page.evaluate(MEASURE)
                    print(f"{args.to / name}: {width} x {height}" + "".join(f"\n  - {f}" for f in found if not board or "sideways" in f))
                    page.close()
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
