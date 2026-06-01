"""
小红书博主主页笔记链接提取器（网络拦截版）
用法: python xhs_crawler.py <profile_url> [--limit 10]

依赖安装:
  pip install playwright
  playwright install chromium
"""

import asyncio
import json
import os
import random
import re
from pathlib import Path
from argparse import ArgumentParser

from playwright.async_api import async_playwright, BrowserContext, Page, Response

COOKIE_FILE = Path(__file__).parent / "xhs_cookies.json"
XHS_HOME = "https://www.xiaohongshu.com"

# XHS 加载博主主页时调用的笔记列表接口（两种域名都可能出现）
USER_POSTED_PATTERN = re.compile(r"sns/web/v1/user_posted")


# ── 反爬工具 ──────────────────────────────────────────────────────────────────

async def human_delay(min_ms: int = 800, max_ms: int = 2500) -> None:
    await asyncio.sleep(random.uniform(min_ms / 1000, max_ms / 1000))


async def random_mouse_drift(page: Page) -> None:
    viewport = page.viewport_size or {"width": 1280, "height": 800}
    for _ in range(random.randint(2, 5)):
        x = random.randint(100, viewport["width"] - 100)
        y = random.randint(100, viewport["height"] - 100)
        await page.mouse.move(x, y, steps=random.randint(5, 15))
        await asyncio.sleep(random.uniform(0.05, 0.2))


async def human_scroll(page: Page, times: int = 3) -> None:
    for _ in range(times):
        await random_mouse_drift(page)
        delta = random.randint(400, 900)
        await page.mouse.wheel(0, delta)
        await human_delay(600, 1800)
        if random.random() < 0.2:
            await page.mouse.wheel(0, -random.randint(80, 200))
            await human_delay(300, 700)


# ── Cookie 持久化 ─────────────────────────────────────────────────────────────

def allow_saved_cookies() -> bool:
    return os.getenv("XHS_USE_SAVED_COOKIES", "1").lower() in {"1", "true", "yes"}


def allow_cookie_persist() -> bool:
    return os.getenv("XHS_PERSIST_LOGIN_COOKIES", "1").lower() in {"1", "true", "yes"}


async def save_cookies(context: BrowserContext, force: bool = False) -> None:
    if not force and not allow_cookie_persist():
        print("[cookies] 当前设置为不写入 xhs_cookies.json。")
        return
    cookies = await context.cookies()
    COOKIE_FILE.write_text(json.dumps(cookies, ensure_ascii=False, indent=2))
    print(f"[cookies] 已保存 {len(cookies)} 条 → {COOKIE_FILE}")


async def load_cookies(context: BrowserContext, force: bool = False) -> bool:
    if not force and not allow_saved_cookies():
        print("[cookies] 当前设置为不读取 xhs_cookies.json。")
        return False
    if not COOKIE_FILE.exists():
        return False
    cookies = json.loads(COOKIE_FILE.read_text())
    valid_same_sites = {"Strict", "Lax", "None"}
    cleaned_cookies = []
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        cleaned = {
            "name": cookie.get("name", ""),
            "value": cookie.get("value", ""),
            "domain": cookie.get("domain", ""),
            "path": cookie.get("path", "/"),
        }
        if cookie.get("url"):
            cleaned["url"] = cookie["url"]
        if cookie.get("expires"):
            cleaned["expires"] = cookie["expires"]
        if cookie.get("httpOnly"):
            cleaned["httpOnly"] = cookie["httpOnly"]
        if cookie.get("secure"):
            cleaned["secure"] = cookie["secure"]
        same_site = cookie.get("sameSite")
        if same_site in valid_same_sites:
            cleaned["sameSite"] = same_site
        if cleaned["name"] and cleaned["value"]:
            cleaned_cookies.append(cleaned)

    if not cleaned_cookies:
        return False

    await context.add_cookies(cleaned_cookies)
    print(f"[cookies] 已加载 {len(cleaned_cookies)} 条 ← {COOKIE_FILE}")
    return True


# ── 登录检测 & 登录流程 ───────────────────────────────────────────────────────

async def is_logged_in(page: Page) -> bool:
    try:
        await page.wait_for_selector(
            "div.user-info, .side-bar .user-avatar, a[href*='/user/profile']",
            timeout=5000,
        )
        return True
    except Exception:
        return False


async def interactive_login(page: Page, context: BrowserContext, persist: bool = True) -> None:
    print("\n[login] 未检测到有效登录态，请在浏览器中手动登录小红书...")
    await page.goto(f"{XHS_HOME}/login", wait_until="domcontentloaded")
    await page.wait_for_selector(
        "div.user-info, .side-bar .user-avatar, a[href*='/user/profile']",
        timeout=120_000,
    )
    print("[login] 登录成功！")
    if persist:
        await save_cookies(context, force=True)


# ── 网络拦截：从 API 响应中提取带 token 的笔记链接 ────────────────────────────

def parse_notes_from_response(data: dict) -> list[dict]:
    """
    从 /user_posted 接口的 JSON 响应中提取笔记列表。
    返回 [{"note_id": ..., "xsec_token": ..., "title": ...}, ...]
    """
    notes = []
    # 结构: data.data.notes[] 或 data.notes[]
    items = (
        data.get("data", {}).get("notes")
        or data.get("notes")
        or []
    )
    for item in items:
        note_id = item.get("note_id") or item.get("id")
        xsec_token = item.get("xsec_token", "")
        title = (
            item.get("display_title")
            or item.get("title")
            or item.get("desc", "")[:30]
        )
        if note_id:
            notes.append({
                "note_id": note_id,
                "xsec_token": xsec_token,
                "title": title,
            })
    return notes


async def collect_note_links(
    page: Page, profile_url: str, limit: int = 10
) -> list[str]:
    """
    拦截 XHS /user_posted API 响应，提取带新鲜 xsec_token 的笔记 URL。
    """
    collected: list[str] = []
    seen_ids: set[str] = set()

    async def on_response(response: Response) -> None:
        if not USER_POSTED_PATTERN.search(response.url):
            return
        try:
            data = await response.json()
        except Exception:
            return

        notes = parse_notes_from_response(data)
        for note in notes:
            nid = note["note_id"]
            if nid in seen_ids:
                continue
            seen_ids.add(nid)
            token = note["xsec_token"]
            if token:
                url = (
                    f"{XHS_HOME}/explore/{nid}"
                    f"?xsec_token={token}&xsec_source=pc_user"
                )
            else:
                url = f"{XHS_HOME}/explore/{nid}"
                print(f"  [warn] note {nid} 无 xsec_token，链接可能失效")
            collected.append(url)
            print(f"  [{len(collected):02d}] {note['title'] or nid}  →  {url}")

    page.on("response", on_response)

    print(f"\n[crawler] 正在打开博主主页: {profile_url}")
    await page.goto(profile_url, wait_until="domcontentloaded")
    await human_delay(2000, 3500)

    try:
        await page.wait_for_selector(
            "section.note-item, div.note-item, a[href*='/explore/']",
            timeout=15_000,
        )
    except Exception:
        print("[crawler] 警告：未找到笔记列表，可能需要验证码或页面结构变化")

    max_scrolls = 20
    for round_n in range(max_scrolls):
        if len(collected) >= limit:
            break

        print(f"[crawler] 已收集 {len(collected)} 条，滚动加载... (第{round_n+1}轮)")
        await human_scroll(page, times=random.randint(2, 4))
        await human_delay(800, 1500)

        at_bottom = await page.evaluate(
            "window.scrollY + window.innerHeight >= document.body.scrollHeight - 300"
        )
        if at_bottom:
            print("[crawler] 已到达页面底部")
            break

    page.remove_listener("response", on_response)
    return collected[:limit]


# ── 主流程 ────────────────────────────────────────────────────────────────────

async def main(profile_url: str, limit: int) -> None:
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
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', { get: () => [1,2,3,4,5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
            window.chrome = { runtime: {} };
        """)

        page = await context.new_page()

        cookie_loaded = await load_cookies(context)
        await page.goto(XHS_HOME, wait_until="domcontentloaded")
        await human_delay(1000, 2000)

        if not await is_logged_in(page):
            if cookie_loaded:
                print("[login] Cookie 已过期，重新登录...")
            await interactive_login(page, context)

        note_links = await collect_note_links(page, profile_url, limit=limit)

        await save_cookies(context)
        await browser.close()

    print(f"\n{'='*60}")
    print(f"共提取 {len(note_links)} 条带 token 的笔记链接：")
    print("="*60)
    for i, url in enumerate(note_links, 1):
        print(f"{i:02d}. {url}")

    out_file = Path(__file__).parent / "note_links.txt"
    out_file.write_text("\n".join(note_links))
    print(f"\n[output] 已保存到 {out_file}")


if __name__ == "__main__":
    parser = ArgumentParser(description="小红书博主笔记链接提取器")
    parser.add_argument("profile_url", help="博主主页 URL")
    parser.add_argument("--limit", type=int, default=10, help="最多提取条数（默认 10）")
    args = parser.parse_args()

    asyncio.run(main(args.profile_url, args.limit))
