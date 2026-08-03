"""Headless browser E2E test — verifies walkforward equity curve renders in real browser."""
import asyncio
import json
import time
from pathlib import Path

async def main():
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 900})

        print("[1] Opening http://localhost:8905/test_e2e.html ...")
        await page.goto("http://localhost:8905/test_e2e.html", wait_until="domcontentloaded")
        await page.wait_for_timeout(2000)

        # Wait for test results to appear
        print("[2] Waiting for E2E tests to run...")
        deadline = time.time() + 180
        while time.time() < deadline:
            text = await page.inner_text("body")
            if "PASS" in text and "FAIL" in text:
                # Check if all tests completed
                tests = await page.query_selector_all(".test")
                pending = await page.query_selector_all(".test.pending")
                if len(pending) == 0 and len(tests) > 0:
                    break
            await page.wait_for_timeout(2000)

        # Collect results
        tests = await page.query_selector_all(".test")
        results = []
        for t in tests:
            cls = await t.get_attribute("class")
            text = await t.inner_text()
            status = "PASS" if "pass" in cls else ("FAIL" if "fail" in cls else "PENDING")
            results.append((status, text))

        print(f"\n[3] Test Results ({len(results)} tests):")
        for status, text in results:
            icon = "✓" if status == "PASS" else ("✗" if status == "FAIL" else "○")
            print(f"  {icon} [{status}] {text}")

        # Check if chart rendered
        chart_el = await page.query_selector("#chart canvas")
        chart_rendered = chart_el is not None
        print(f"\n[4] ECharts canvas element: {'FOUND' if chart_rendered else 'NOT FOUND'}")

        # Take screenshot
        out = Path(__file__).parent / "test_result.png"
        await page.screenshot(path=str(out), full_page=True)
        print(f"[5] Screenshot saved: {out}")

        # Check log output
        log_el = await page.query_selector("#log")
        if log_el:
            log_text = await log_el.inner_text()
            print(f"\n[6] Browser log ({log_text.count(chr(10))} lines):")
            for line in log_text.strip().split("\n")[-15:]:
                print(f"  {line}")

        passed = sum(1 for s, _ in results if s == "PASS")
        failed = sum(1 for s, _ in results if s == "FAIL")
        print(f"\n{'='*50}")
        print(f"RESULT: {passed}/{len(results)} passed, {failed} failed")
        print(f"Chart rendered: {chart_rendered}")
        print(f"{'='*50}")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
