"""Optional real-browser check. Seed revision_demo.py and start the configured desk first."""
import argparse
import os

from playwright.sync_api import expect, sync_playwright


def smoke(url):
    with sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True, executable_path=os.getenv("CHROMIUM_BINARY"))
        for width in (1280, 390):
            page = browser.new_page(viewport={"width": width, "height": 840})
            try:
                page.goto(url)
                expect(page.locator("#draft")).to_contain_text("Ready for analyst review")
                page.get_by_role("button", name="View saved handoff").click()
                page.select_option("#revision", "capture-corrected")
                expect(page.locator("#revision-changes")).to_contain_text("amount_minor · 1210 → 1227")
                expect(page.locator("#handoff")).to_contain_text("1227")
                page.select_option("#revision", "capture-original")
                expect(page.locator("#revision-changes")).to_contain_text("Original saved handoff")
                expect(page.locator("#handoff")).to_contain_text("1210")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                print(f"PASS revision desk {width}px")
            finally:
                page.close()
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    smoke(parser.parse_args().url)
