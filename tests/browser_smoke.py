"""Optional local Chromium desk smoke. Requires Playwright and a running desk."""
import argparse
import os
from playwright.sync_api import expect, sync_playwright

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--url", default="http://127.0.0.1:8765")
a=p.parse_args()
with sync_playwright() as driver:
    browser=driver.chromium.launch(headless=True,executable_path=os.getenv("CHROMIUM_BINARY"))
    for width,height in ((1280,800),(390,840)):
        context=browser.new_context(viewport={"width":width,"height":height})
        page=context.new_page()
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        assert page.goto(a.url).status==200
        expect(page.get_by_role("heading",name="Evidence before disposition.")).to_be_visible()
        expect(page.locator("#draft")).to_contain_text("delivery-2024v1")
        page.locator("#date").fill("2025-01-01")
        page.get_by_role("button",name="Replay case").click()
        expect(page.locator("#draft")).to_contain_text("What-if only")
        expect(page.locator("#draft")).to_contain_text("Abstain")
        page.locator("#date").fill("2024-07-02")
        page.locator("#visibility").select_option("case-001:document")
        page.get_by_role("button",name="Replay case").click()
        expect(page.locator("#draft")).to_contain_text("missing document")
        page.locator("#visibility").select_option("")
        page.locator("#fault").select_option("delay")
        page.get_by_role("button",name="Replay case").click()
        expect(page.locator("#draft")).to_contain_text("Ready for analyst review")
        expect(page.locator("#citations")).to_contain_text("payments · attempt 1 · timeout")
        expect(page.locator("#citations")).to_contain_text("payments · attempt 2 · ok")
        with page.expect_download() as download:
            page.get_by_role("button",name="Export trace").click()
        assert download.value.suggested_filename=="case-001-trace.json"
        page.get_by_role("button",name="Load scorecard").click()
        expect(page.locator("#score")).to_contain_text('"fully_supported": 40', timeout=15000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors,errors
        context.close()
        print(f"PASS {width}x{height}")
    browser.close()
