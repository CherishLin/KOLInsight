"""
Open a clean Xiaohongshu login browser.

Usage:
  python3 refresh_xhs_cookies.py
  python3 refresh_xhs_cookies.py --no-save

By default, this script writes xhs_cookies.json so the next crawl can reuse
the latest scanned login state. Pass --no-save only for a one-time login test.
"""

from __future__ import annotations

import asyncio
import os
import sys

from playwright.async_api import async_playwright

from xhs_crawler import XHS_HOME, interactive_login


async def main() -> None:
    should_save = "--no-save" not in sys.argv
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
            Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh','en']});
            window.chrome = {runtime: {}};
        """)
        page = await context.new_page()
        await page.goto(f"{XHS_HOME}/login", wait_until="domcontentloaded")
        await interactive_login(page, context, persist=should_save)
        await browser.close()
        if should_save:
            print(f"[cookies] 新登录态已写入：{os.path.join(os.path.dirname(__file__), 'xhs_cookies.json')}")
        else:
            print("[cookies] 已完成登录测试；未写入 xhs_cookies.json。")


if __name__ == "__main__":
    asyncio.run(main())
