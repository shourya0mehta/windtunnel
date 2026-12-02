"""Screenshot a rendered report at desktop and phone widths (for checking the renderer)."""
import sys
from playwright.sync_api import sync_playwright

src, out = sys.argv[1], sys.argv[2]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    for name, w, hgt in (("desk", 1440, 900), ("phone", 390, 844)):
        pg = b.new_page(viewport={"width": w, "height": hgt}, device_scale_factor=1)
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto("file://" + src)
        pg.wait_for_timeout(2200)
        pg.screenshot(path=f"{out}-{name}-top.png")
        pg.screenshot(path=f"{out}-{name}-full.png", full_page=True)
        print(name, "errors:", errs or "none", "height:", pg.evaluate("document.body.scrollHeight"))
    b.close()
