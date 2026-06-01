"""
小红书博主笔记分析工具
用法: python xhs_analyze.py <profile_url> [--limit 10]
"""

import asyncio
import json
import random
import re
import subprocess
import sys
import time
from argparse import ArgumentParser
from pathlib import Path

from playwright.async_api import async_playwright
from xhs_crawler import (
    XHS_HOME, COOKIE_FILE,
    load_cookies, save_cookies,
    is_logged_in, interactive_login,
    collect_note_links, human_delay,
)

LOCAL_COOKIE_FILE = Path(__file__).parent / "xhs_cookies.json"


# ── Step 1：启动浏览器，调用 xhs_crawler 爬链接 ───────────────────────────────

async def get_note_links(profile_url: str, limit: int) -> list[str]:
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
                print("[login] Cookie 已过期，请重新登录...")
            await interactive_login(page, context)

        links = await collect_note_links(page, profile_url, limit=limit)
        await save_cookies(context)
        await browser.close()

    return links


# ── Step 2：循环调用 redbook read ─────────────────────────────────────────────

def redbook_read(url: str) -> dict:
    try:
        cmd = ["redbook", "read", url, "--json"]
        cookie_string = load_redbook_cookie_string()
        if cookie_string:
            cmd.extend(["--cookie-string", cookie_string])
        result = subprocess.run(
            cmd,
            capture_output=True, text=True, timeout=45,
        )
        stdout = result.stdout or ""
        stderr = result.stderr or ""
        idx = stdout.find("{")
        if idx != -1:
            return json.loads(stdout[idx:])
        stdout = summarize_command_text(stdout) or "空"
        stderr = summarize_command_text(stderr) or "空"
        if result.returncode != 0:
            return {"error": f"redbook read 返回码 {result.returncode}；stdout={stdout}；stderr={stderr}"}
        return {"error": f"redbook read 未返回 JSON；stdout={stdout}；stderr={stderr}"}
    except subprocess.TimeoutExpired:
        return {"error": "读取超时：redbook read 超过 45 秒无响应"}
    except json.JSONDecodeError as e:
        return {"error": f"JSON 解析失败：{e.msg}"}
    except Exception as e:
        return {"error": str(e)}


def load_redbook_cookie_string() -> str:
    if not LOCAL_COOKIE_FILE.exists():
        return ""
    try:
        cookies = json.loads(LOCAL_COOKIE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return ""
    values = {c.get("name"): c.get("value") for c in cookies}
    if values.get("a1") and values.get("web_session"):
        return f"a1={values['a1']}; web_session={values['web_session']}"
    return ""


def batch_read(urls: list[str]) -> list[dict]:
    results = []
    for i, url in enumerate(urls, 1):
        print(f"  [{i}/{len(urls)}] {url[:70]}")
        data = redbook_read(url)
        data["_url"] = url
        if "error" in data:
            print(f"         ✗ {data['error']}")
        else:
            info = data.get("interact_info", {})
            print(f"         ✓ 《{data.get('title', '')}》  赞 {info.get('liked_count', '-')}  藏 {info.get('collected_count', '-')}")
        results.append(data)
        if i < len(urls):
            time.sleep(random.uniform(3, 6))
    return results


# ── Step 3：打印总结报告 ──────────────────────────────────────────────────────

def to_num(val) -> float:
    s = str(val or "").strip()
    if "亿" in s: return float(s.replace("亿", "")) * 1e8
    if "万" in s: return float(s.replace("万", "")) * 1e4
    try: return float(s)
    except: return 0.0


def summarize_command_text(text: str, limit: int = 180) -> str:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return ""
    return cleaned[:limit] + ("..." if len(cleaned) > limit else "")


def print_report(notes: list[dict]) -> None:
    ok = [n for n in notes if "error" not in n]
    fail = [n for n in notes if "error" in n]

    author = ok[0].get("user", {}).get("nickname", "未知") if ok else "未知"
    print(f"\n{'='*58}")
    print(f"  博主：{author}　成功 {len(ok)} 条 / 失败 {len(fail)} 条")
    print(f"{'='*58}")

    if not ok:
        return

    # 明细表
    print(f"{'#':<3} {'标题':<22} {'类型':<4} {'赞':>6} {'藏':>6} {'评':>6}")
    print(f"{'-'*52}")
    for i, n in enumerate(ok, 1):
        title = (n.get("title") or "")[:20]
        ntype = "视频" if n.get("type") == "video" else "图文"
        info  = n.get("interact_info", {})
        print(f"{i:<3} {title:<22} {ntype:<4} "
              f"{str(info.get('liked_count','-')):>6} "
              f"{str(info.get('collected_count','-')):>6} "
              f"{str(info.get('comment_count','-')):>6}")

    # 统计摘要
    likes    = [to_num(n.get("interact_info", {}).get("liked_count"))    for n in ok]
    collects = [to_num(n.get("interact_info", {}).get("collected_count")) for n in ok]
    avg_l = sum(likes) / len(likes)
    avg_c = sum(collects) / len(collects)
    ratios = [c/l for l, c in zip(likes, collects) if l > 0]
    avg_r  = sum(ratios) / len(ratios) if ratios else 0
    ctype  = "工具型" if avg_r > 0.4 else ("认知型" if avg_r > 0.2 else "娱乐型")
    top    = max(ok, key=lambda n: to_num(n.get("interact_info", {}).get("liked_count")))

    # 高频标签
    tag_cnt: dict[str, int] = {}
    for n in ok:
        for t in n.get("tag_list", []):
            name = t.get("name", "")
            tag_cnt[name] = tag_cnt.get(name, 0) + 1
    top_tags = sorted(tag_cnt.items(), key=lambda x: -x[1])[:5]

    print(f"\n── 摘要 {'─'*46}")
    print(f"平均点赞 {avg_l:,.0f}　平均收藏 {avg_c:,.0f}　收/赞比 {avg_r:.0%}（{ctype}）")
    print(f"最热笔记 《{top.get('title','')}》— 赞 {top.get('interact_info',{}).get('liked_count','-')}")
    if top_tags:
        print(f"高频标签 " + "  ".join(f"#{t}({c})" for t, c in top_tags))
    if fail:
        print(f"\n── 失败 {'─'*46}")
        for n in fail:
            print(f"  {n.get('_url','')[:60]}  {n['error']}")
    print(f"{'='*58}\n")


# ── 主流程 ────────────────────────────────────────────────────────────────────

async def main(profile_url: str, limit: int) -> None:
    print(f"\n[Step 1] 爬取博主笔记链接（前 {limit} 条）...")
    links = await get_note_links(profile_url, limit)
    if not links:
        print("[error] 未爬取到任何链接，退出")
        sys.exit(1)

    print(f"\n[Step 2] 批量读取 {len(links)} 条笔记...")
    notes = batch_read(links)

    print(f"\n[Step 3] 生成报告...")
    print_report(notes)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("profile_url", help="博主主页 URL")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    asyncio.run(main(args.profile_url, args.limit))
