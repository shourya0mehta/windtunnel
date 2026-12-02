"""Click through the studio and a saved report the way a person would, and fail on any console error.

usage: python scripts/studio_smoke.py STUDIO_URL [REPORT.html ...]

Live studio: for every strategy in the folder, open it, open its newest run, select every block and every cable,
open every results tab, open the market picker and the template gallery, hide and show the palette.
Reports: select every block and open every tab, at desktop and phone sizes.
"""
import asyncio
import json
import sys
import urllib.parse
import urllib.request

from playwright.async_api import async_playwright

TABS = ["Overview", "Money", "Calibration", "Fills", "Notes"]


async def click_all(pg, errs, where):
    n0 = len(errs)
    nodes = await pg.eval_on_selector_all(".node", "els => els.map(e => e.dataset.id)")
    for nid in nodes:
        await pg.click(f".node[data-id='{nid}'] header")
        await pg.wait_for_timeout(120)
        if not await pg.locator(".inspector h2, .inspector input[aria-label='Block name']").count():
            errs.append(f"{where}: inspector empty after selecting {nid}")
    cables = await pg.eval_on_selector_all(".cable:not(.ghost)", "els => els.map(e => e.dataset.key)")
    for key in cables[:12]:
        await pg.evaluate("k => document.querySelector(`.cable[data-key=\"${k}\"] .hit`)"
                          ".dispatchEvent(new MouseEvent('click', {bubbles: true}))", key)
        await pg.wait_for_timeout(80)
    if await pg.locator(".res-bar").count():
        for t in TABS:
            await pg.click(f".res-bar .tab:has-text('{t}')")
            await pg.wait_for_timeout(150)
    return len(nodes), len(cables), len(errs) - n0


async def main(url, reports):
    errs = []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        boot = json.load(urllib.request.urlopen(f"{url}/api/boot"))
        pg = await b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errs.append(f"console: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errs.append(f"page: {e}"))
        for gr in boot["graphs"]:
            q = urllib.parse.quote(gr["path"])
            await pg.goto(f"{url}/?path={q}")
            await pg.wait_for_timeout(1200)
            if await pg.locator(".inspector button.mrow").count():
                await pg.click(".inspector button.mrow >> nth=0")
                await pg.wait_for_timeout(700)
            n, c, e = await click_all(pg, errs, gr["path"])
            print(f"live  {gr['path']:28s} {n} blocks, {c} cables, {e} errors")
        # pickers and the palette, once
        await pg.click(".chip >> nth=0")
        await pg.wait_for_timeout(400)
        await pg.keyboard.press("Escape")
        await pg.click(".top-actions button:has-text('New')")
        await pg.wait_for_timeout(400)
        await pg.keyboard.press("Escape")
        await pg.click(".pal-head .tool")
        await pg.wait_for_timeout(200)
        await pg.click(".pal-open")
        await pg.wait_for_timeout(200)
        print("live  picker, gallery, palette:", "ok" if not errs else f"{len(errs)} errors so far")
        await pg.close()
        for rep in reports:
            for vp in ({"width": 1440, "height": 900}, {"width": 390, "height": 844}):
                pg = await b.new_page(viewport=vp)
                pg.on("console", lambda m: errs.append(f"console: {m.text}") if m.type == "error" else None)
                pg.on("pageerror", lambda e: errs.append(f"page: {e}"))
                await pg.goto(f"file://{rep}")
                await pg.wait_for_timeout(1000)
                if vp["width"] > 600:
                    n, c, e = await click_all(pg, errs, rep)
                else:
                    for t in TABS:
                        await pg.click(f".res-bar .tab:has-text('{t}')")
                        await pg.wait_for_timeout(120)
                    n, c, e = 0, 0, 0
                w = await pg.evaluate("document.documentElement.scrollWidth")
                print(f"report {vp['width']:4d}px {rep.split('/')[-2]} {n} blocks, {c} cables, {e} errors, scroll width {w}")
                if w > vp["width"]:
                    errs.append(f"{rep}: page wider than the screen at {vp['width']}px")
                await pg.close()
        await b.close()
    for e in errs:
        print("ERROR", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1], sys.argv[2:])))
