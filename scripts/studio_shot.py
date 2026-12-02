"""Screenshot the studio (or a saved report) at desktop and phone sizes; print console errors.
usage: python scripts/studio_shot.py URL OUT_PREFIX [--actions FILE]"""
import asyncio
import sys

from playwright.async_api import async_playwright


async def main(url, out):
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome")
        for name, vp in (("desk", {"width": 1440, "height": 900}), ("phone", {"width": 390, "height": 844})):
            pg = await b.new_page(viewport=vp, device_scale_factor=1)
            errs = []
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: errs.append(str(e)))
            await pg.goto(url)
            await pg.wait_for_timeout(1800)
            await pg.screenshot(path=f"{out}-{name}.png")
            if name == "desk":
                await pg.screenshot(path=f"{out}-{name}-full.png", full_page=True)
            print(name, "errors:", errs or "none", "scrollWidth:", await pg.evaluate("document.documentElement.scrollWidth"))
            await pg.close()
        await b.close()

asyncio.run(main(sys.argv[1], sys.argv[2]))
