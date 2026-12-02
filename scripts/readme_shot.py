"""Screenshot the live studio with a strategy's latest run open, for the README.
usage: python scripts/readme_shot.py STUDIO_URL GRAPH_PATH OUT_PNG [--tab overview] [--hide-palette]"""
import argparse
import asyncio
import json
import urllib.parse
import urllib.request

from playwright.async_api import async_playwright


async def main(a):
    q = urllib.parse.quote(a.graph)
    runs = json.load(urllib.request.urlopen(f"{a.url}/api/graph?path={q}"))["runs"]
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        pg = await b.new_page(viewport={"width": a.width, "height": a.height}, device_scale_factor=a.scale)
        errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        await pg.goto(f"{a.url}/?path={q}")
        await pg.wait_for_timeout(1500)
        # drive the page the way a person would: hide the palette, open the newest run, pick a tab, fit
        if a.hide_palette:
            await pg.click(".pal-head .tool")
        if runs:
            await pg.click(".inspector button.mrow >> nth=0")
            await pg.wait_for_timeout(900)
            if a.tab != "overview":
                await pg.click(f".res-bar .tab:has-text('{a.tab.capitalize()}')")
        await pg.click(".canvas-tools .tool[aria-label^='Fit']")
        await pg.wait_for_timeout(600)
        if a.select:
            await pg.click(f".node[data-id='{a.select}'] header")
        await pg.wait_for_timeout(700)
        await pg.screenshot(path=a.out)
        print("errors:", errs or "none", "| run:", runs[0]["id"] if runs else "none")
        await b.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("url"); ap.add_argument("graph"); ap.add_argument("out")
    ap.add_argument("--tab", default="overview"); ap.add_argument("--hide-palette", action="store_true")
    ap.add_argument("--select", default="", help="a block to select, so the inspector shows it")
    ap.add_argument("--width", type=int, default=1440); ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--scale", type=float, default=2)
    asyncio.run(main(ap.parse_args()))
