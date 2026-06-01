"""
达人分析系统 — 后端服务
运行: pip install flask && python server.py
访问: http://localhost:5000
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import traceback

from flask import Flask, Response, jsonify, request, stream_with_context
from analysis_engine import (
    TRACK_CATEGORIES,
    build_ai_prompt,
    build_report,
    find_recent_cache,
    normalize_note,
    normalize_notes,
)

sys.path.insert(0, os.path.dirname(__file__))

app = Flask(__name__)
_tasks: dict[str, "TaskQueue"] = {}

HISTORY_FILE = os.path.join(os.path.dirname(__file__), "history.json")
COOKIE_FILE = os.path.join(os.path.dirname(__file__), "xhs_cookies.json")


def load_local_env() -> None:
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception as exc:
        print(f"⚠️ 本地 .env 读取失败：{exc}")


load_local_env()
llm_client = None

try:
    if os.getenv("DASHSCOPE_API_KEY") or os.getenv("QWEN_API_KEY"):
        from llm_client import LLMClient

        llm_client = LLMClient()
        print("✅ 千问多模态客户端已启用")
    else:
        print("ℹ️ 未设置 DASHSCOPE_API_KEY/QWEN_API_KEY，千问分析关闭，使用规则分析")
except Exception as exc:
    llm_client = None
    print(f"⚠️ 千问客户端初始化失败，使用规则分析：{exc}")


def use_saved_cookies() -> bool:
    return os.getenv("XHS_USE_SAVED_COOKIES", "1").lower() in {"1", "true", "yes"}


def persist_login_cookies() -> bool:
    return os.getenv("XHS_PERSIST_LOGIN_COOKIES", "1").lower() in {"1", "true", "yes"}


def cookies_to_redbook_string(cookies: list[dict]) -> str:
    wanted = {"a1", "web_session"}
    pairs = []
    seen = set()
    for cookie in cookies:
        name = cookie.get("name")
        value = cookie.get("value")
        if name in wanted and value and name not in seen:
            pairs.append(f"{name}={value}")
            seen.add(name)
    return "; ".join(pairs) if len(seen) == len(wanted) else ""


def collect_multimodal_image_urls(notes: list[dict], limit: int = 15) -> list[str]:
    urls: list[str] = []
    for note in notes:
        images = list(note.get("images") or [])
        if not images and note.get("cover_url"):
            images = [note["cover_url"]]
        for image_url in images[:2]:
            if image_url and image_url not in urls:
                urls.append(image_url)
            if len(urls) >= limit:
                return urls
    return urls


def run_llm_analysis(notes: list[dict], selected_track: str, tq: "TaskQueue" | None = None) -> dict | None:
    if not llm_client:
        if tq:
            tq.log("千问 API 未启用，使用规则分析生成报告")
        return None

    image_urls = collect_multimodal_image_urls(notes)
    if tq:
        tq.log(f"正在调用千问多模态进行深度分析（图片/封面 {len(image_urls)} 张）...")
        tq.send("deep_report_status", {
            "state": "generating",
            "message": "千问正在生成完整深度报告，请稍候",
            "sections": [
                "人设定位", "内容主题", "语言风格", "粉丝偏好", "标题特征", "文案结构",
                "发布规律", "近一月笔记情绪及舆论分析", "视觉体系深度分析",
                "赛道适配性分析", "针对性创作优化建议",
            ],
        })
    try:
        prompt = build_ai_prompt(notes, selected_track)
        result = llm_client.analyze_notes(prompt, image_urls=image_urls, temperature=0.3)
    except Exception as exc:
        if tq:
            tq.log(f"千问分析异常，已回退规则分析：{exc}")
        return None

    if result:
        if tq:
            tq.log("千问深度分析完成，正在合并模板化报告")
            tq.send("deep_report_status", {"state": "complete", "message": "千问深度报告生成完成"})
        return result
    if tq:
        tq.log("千问返回空结果，使用规则分析生成报告")
    return None


def load_history() -> list:
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        return json.loads(open(HISTORY_FILE, encoding="utf-8").read())
    except Exception:
        return []


def save_history(records: list):
    open(HISTORY_FILE, "w", encoding="utf-8").write(
        json.dumps(records, ensure_ascii=False, indent=2)
    )


def summarize_command_text(text: str, limit: int = 180) -> str:
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return ""
    return cleaned[:limit] + ("..." if len(cleaned) > limit else "")


def is_redbook_available() -> bool:
    """检查 redbook 命令是否可用"""
    try:
        res = subprocess.run(
            ["which", "redbook"],
            capture_output=True, text=True, timeout=5,
        )
        return res.returncode == 0 and bool(res.stdout.strip())
    except Exception:
        return False


def load_xhs_cookie_string() -> str:
    if not use_saved_cookies():
        return ""
    if not os.path.exists(COOKIE_FILE):
        return ""
    try:
        cookies = json.loads(open(COOKIE_FILE, encoding="utf-8").read())
    except Exception:
        return ""
    wanted = {"a1", "web_session"}
    pairs = []
    for cookie in cookies:
        name = cookie.get("name")
        value = cookie.get("value")
        if name in wanted and value:
            pairs.append(f"{name}={value}")
    return "; ".join(pairs) if len(pairs) == len(wanted) else ""


def cookie_refresh_hint() -> str:
    return (
        "当前没有可用登录态或被风控。请在弹出的浏览器里手动登录；"
        "登录成功后系统会保存本次 cookie，后续优先复用。"
    )


def run_redbook_read(url: str, cookie_string: str = "") -> subprocess.CompletedProcess:
    cmd = ["redbook", "read", url, "--json"]
    if cookie_string:
        cmd.extend(["--cookie-string", cookie_string])
    return subprocess.run(
        cmd,
        capture_output=True, text=True, timeout=60,
    )


def read_note_with_redbook(url: str, cookie_string: str = "") -> dict:
    # 先检查 redbook 命令是否存在
    if not is_redbook_available():
        return {
            "error": "redbook 命令未安装，请先运行: npm install -g @blueedtech/redbook",
            "_url": url,
        }

    cookie_string = cookie_string or load_xhs_cookie_string()
    last_error = ""
    for attempt in range(1, 4):
        try:
            res = run_redbook_read(url, cookie_string)
        except subprocess.TimeoutExpired:
            last_error = "读取超时：redbook read 超过 60 秒无响应"
            if attempt < 3:
                time.sleep(2 * attempt)
                continue
            return {"error": last_error, "_url": url}
        except FileNotFoundError:
            return {
                "error": "redbook 命令未找到，请先安装: npm install -g @blueedtech/redbook",
                "_url": url,
            }
        except Exception as e:
            last_error = f"读取命令异常：{e}"
            if attempt < 3:
                time.sleep(2 * attempt)
                continue
            return {"error": last_error, "_url": url}

        stdout = res.stdout or ""
        stderr = res.stderr or ""
        idx = stdout.find("{")
        if idx != -1:
            try:
                note = json.loads(stdout[idx:])
                note["_url"] = url
                if attempt > 1:
                    note["_retry_count"] = attempt
                return note
            except json.JSONDecodeError as e:
                last_error = (
                    f"JSON 解析失败：{e.msg}；stdout={summarize_command_text(stdout)}；"
                    f"stderr={summarize_command_text(stderr)}"
                )
        elif not stdout.strip() and not stderr.strip():
            last_error = (
                f"redbook read 返回空输出（可能需要登录、cookie 失效或笔记已被删除）；"
                f"返回码={res.returncode}"
            )
        else:
            stdout_summary = summarize_command_text(stdout) or "空"
            stderr_summary = summarize_command_text(stderr) or "空"
            if res.returncode != 0:
                last_error = f"redbook read 返回码 {res.returncode}；stdout={stdout_summary}；stderr={stderr_summary}"
            else:
                last_error = f"redbook read 未返回有效 JSON；stdout={stdout_summary}；stderr={stderr_summary}"

        if attempt < 3 and any(
            token in last_error.lower()
            for token in ("空输出", "empty", "timeout", "timed out", "返回码 1", "未返回有效 json")
        ):
            time.sleep(2 * attempt + random.uniform(0.5, 1.5))
            continue
        break

    err = last_error or "redbook read 读取失败"
    if any(token in err.lower() for token in ("cookie", "login", "session", "登录", "风控", "验证", "captcha", "web_session")):
        err = f"{err}。{cookie_refresh_hint()}"
    return {"error": err, "_url": url}


async def extract_profile_info(page, profile_url: str) -> dict:
    def clean(text: str) -> str:
        return " ".join((text or "").split())

    profile: dict = {"profile_url": profile_url, "source": "profile_page"}
    try:
        await page.wait_for_selector(".user-info, .user-name", timeout=10_000)
    except Exception:
        profile["source"] = "profile_page_partial"

    async def text_of(selector: str) -> str:
        try:
            loc = page.locator(selector)
            if await loc.count() == 0:
                return ""
            return clean(await loc.first.inner_text(timeout=2000))
        except Exception:
            return ""

    async def attr_of(selector: str, attr: str) -> str:
        try:
            loc = page.locator(selector)
            if await loc.count() == 0:
                return ""
            return await loc.first.get_attribute(attr, timeout=2000) or ""
        except Exception:
            return ""

    profile["nickname"] = await text_of(".user-name")
    profile["bio"] = await text_of(".user-desc")
    profile["avatar"] = await attr_of(".user-info .user-image", "src")
    profile["tags"] = []
    try:
        tags = await page.locator(".user-tags .tag-item").evaluate_all(
            "nodes => nodes.map(node => node.textContent || '')"
        )
        profile["tags"] = [clean(tag) for tag in tags if clean(tag)]
    except Exception:
        pass

    user_content = await text_of(".user-content")
    red_id_match = re.search(r"小红书号[:：]\s*([^\s]+)", user_content)
    ip_match = re.search(r"IP属地[:：]\s*([^\s]+)", user_content)
    profile["red_id"] = red_id_match.group(1) if red_id_match else ""
    profile["ip_location"] = ip_match.group(1) if ip_match else ""

    try:
        items = await page.locator(".user-interactions > div").evaluate_all(
            """nodes => nodes.map(node => {
                const count = node.querySelector('.count')?.textContent?.trim() || '';
                const label = node.querySelector('.shows')?.textContent?.trim() || '';
                return { count, label };
            })"""
        )
        for item in items:
            label = item.get("label", "")
            count = item.get("count", "")
            if label == "关注":
                profile["following"] = count
            elif label == "粉丝":
                profile["fans"] = count
            elif "获赞" in label:
                profile["liked_collected"] = count
    except Exception:
        pass

    return profile


class TaskQueue:
    def __init__(self):
        self.q: queue.Queue = queue.Queue()

    def send(self, msg_type: str, data):
        self.q.put({"type": msg_type, "data": data})

    def log(self, msg: str):
        self.send("log", msg)

    def done(self, payload):
        self.send("done", payload)

    def error(self, msg: str):
        self.send("error", msg)


def analyze_worker(task_id: str, profile_url: str, limit: int, selected_track: str, force_refresh: bool = False):
    tq = _tasks[task_id]
    try:
        cached = None if force_refresh else find_recent_cache(load_history(), profile_url)
        if force_refresh:
            tq.log("已选择真实爬取，跳过 30 天缓存...")
        if cached:
            tq.log("命中 30 天内缓存记录，复用历史采集数据...")
            cached_notes = cached.get("notes", [])[:limit]
            cached_creator = cached.get("creator_profile") or cached.get("report", {}).get("creator_profile", {})
            tq.send("profile", cached_creator)
            tq.send("total", len(cached_notes))
            for note in cached_notes:
                tq.send("note", note)
                time.sleep(0.05)
            llm_analysis = run_llm_analysis(cached_notes, selected_track, tq)
            report = build_report(cached_notes, selected_track, cached_creator, llm_analysis)
            cached_copy = {**cached, "notes": cached_notes, "note_count": len(cached_notes), "creator_profile": report.get("creator_profile", {}), "report": report, "selected_track": selected_track}
            tq.done({"notes": cached_notes, "report": report, "record": cached_copy, "cached": True})
            return

        from playwright.async_api import async_playwright
        from xhs_crawler import (
            XHS_HOME, collect_note_links, human_delay,
            interactive_login, is_logged_in,
            load_cookies, save_cookies,
        )

        tq.log("正在启动浏览器...")
        should_use_saved_cookies = use_saved_cookies()
        should_persist_login = persist_login_cookies()
        if should_use_saved_cookies:
            tq.log("已开启本地 cookie 复用：优先读取 xhs_cookies.json")
        else:
            tq.log("当前设置为不读取本地 xhs_cookies.json；请在弹出的浏览器中手动登录本次会话。")

        async def do_crawl():
            async with async_playwright() as pw:
                headless = os.getenv("XHS_HEADLESS", "0").lower() in {"1", "true", "yes"}
                browser = await pw.chromium.launch(
                    headless=headless,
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

                cookie_loaded = await load_cookies(context, force=True) if should_use_saved_cookies else False
                await page.goto(XHS_HOME, wait_until="domcontentloaded")
                await human_delay(1000, 2000)
                if not await is_logged_in(page):
                    if cookie_loaded:
                        tq.log("本地 cookie 已失效，请在弹出的浏览器中手动登录...")
                    else:
                        tq.log("请在弹出的浏览器中手动登录小红书；登录成功后会保存本次 cookie。")
                    await interactive_login(page, context, persist=should_persist_login)
                tq.send("profile", {"status": "达人信息采集中"})
                tq.log(f"正在爬取博主主页，目标 {limit} 条笔记...")
                links = await collect_note_links(page, profile_url, limit=limit)
                profile = await extract_profile_info(page, profile_url)
                if profile.get("nickname"):
                    tq.log(f"达人信息采集完成：{profile.get('nickname')} / 粉丝 {profile.get('fans') or '未知'}")
                    tq.send("profile", profile)
                cookie_string = cookies_to_redbook_string(await context.cookies())
                if should_persist_login:
                    await save_cookies(context, force=True)
                else:
                    tq.log("当前设置为不写入 xhs_cookies.json，登录态仅用于本次采集。")
                await browser.close()
                return {"links": links, "profile": profile, "cookie_string": cookie_string}

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        crawl_result = loop.run_until_complete(do_crawl())
        loop.close()
        links = crawl_result.get("links", []) if isinstance(crawl_result, dict) else crawl_result
        creator_profile = crawl_result.get("profile", {}) if isinstance(crawl_result, dict) else {}
        session_cookie_string = crawl_result.get("cookie_string", "") if isinstance(crawl_result, dict) else ""

        if not links:
            tq.error("未能爬取到任何笔记链接，请确认博主主页 URL 是否正确")
            return

        tq.log(f"爬取完成，共 {len(links)} 条，开始逐条读取内容...")
        tq.send("total", len(links))

        notes = []
        for i, url in enumerate(links, 1):
            tq.log(f"正在读取第 {i}/{len(links)} 条...")
            note = read_note_with_redbook(url, cookie_string=session_cookie_string)

            notes.append(note)

            if "error" not in note:
                live_note = normalize_note(note, i)
                live_note["desc"] = (live_note.get("desc") or "")[:80]
                tq.send("note", live_note)
            else:
                tq.send("note_error", {"index": i, "url": url, "error": note["error"]})

            if i < len(links):
                time.sleep(random.uniform(3, 6))

        tq.log("所有笔记读取完毕，正在进行 AI 深度拆解...")

        # 保存历史记录
        # ok_notes：排除 error 字段 且 有实际内容（title 不为空）的笔记
        normalized_notes = normalize_notes(notes)
        print(f"[history] notes total={len(notes)}, ok={len(normalized_notes)}")

        if len(normalized_notes) < 5:
            tq.error(f"成功采集笔记不足 5 条（当前 {len(normalized_notes)} 条），已终止分析")
            return

        llm_analysis = run_llm_analysis(normalized_notes, selected_track, tq)
        report = build_report(normalized_notes, selected_track, creator_profile, llm_analysis)
        tq.send("report", report)

        author = normalized_notes[0].get("author", "未知") if normalized_notes else "未知"
        author_id = normalized_notes[0].get("author_id", "") if normalized_notes else ""

        try:
            records = load_history()
            record = {
                "id": task_id,
                "profile_url": profile_url,
                "selected_track": selected_track,
                "author": author,
                "author_id": author_id,
                "analyzed_at": time.strftime("%Y-%m-%d %H:%M"),
                "note_count": len(normalized_notes),
                "creator_profile": report.get("creator_profile", {}),
                "notes": normalized_notes,
                "report": report,
            }
            records.insert(0, record)
            records = records[:50]
            save_history(records)
            print(f"[history] 保存成功 → {HISTORY_FILE}，共 {len(records)} 条")
        except Exception as he:
            print(f"[history] 保存失败: {he}")
            record = {
                "id": task_id,
                "profile_url": profile_url,
                "selected_track": selected_track,
                "author": author,
                "author_id": author_id,
                "analyzed_at": time.strftime("%Y-%m-%d %H:%M"),
                "note_count": len(normalized_notes),
                "creator_profile": report.get("creator_profile", {}),
                "notes": normalized_notes,
                "report": report,
            }

        tq.done({"notes": normalized_notes, "report": report, "record": record, "cached": False})

    except Exception as e:
        err = f"系统错误：{e}"
        print(err)
        print(traceback.format_exc())
        tq.error(err)


@app.route("/")
def index():
    path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(path, encoding="utf-8") as fh:
        content = fh.read()
    # 强制每次都拉最新, 避免浏览器缓存导致 UI 不更新
    resp = Response(content, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.route("/api/analyze", methods=["POST"])
def start_analyze():
    body = request.get_json(force=True)
    profile_url = (body.get("profile_url") or "").strip()
    limit = max(5, min(30, int(body.get("limit", 10))))
    selected_track = (body.get("track") or "").strip()
    force_refresh = bool(body.get("force_refresh", False))
    if selected_track and selected_track not in TRACK_CATEGORIES:
        return jsonify({"error": "赛道选项不合法"}), 400
    if not profile_url:
        return jsonify({"error": "缺少 profile_url"}), 400
    task_id = str(int(time.time() * 1000))
    _tasks[task_id] = TaskQueue()
    threading.Thread(
        target=analyze_worker, args=(task_id, profile_url, limit, selected_track, force_refresh), daemon=True
    ).start()
    return jsonify({"task_id": task_id})


@app.route("/api/constants")
def constants():
    return jsonify({"tracks": TRACK_CATEGORIES})


@app.route("/api/health")
def health():
    return jsonify({"ok": True, "service": "kol-analyzer", "time": time.strftime("%Y-%m-%d %H:%M:%S")})


@app.route("/api/history")
def history_list():
    records = load_history()
    return jsonify([{
        "id": r["id"],
        "author": r.get("author", ""),
        "profile_url": r.get("profile_url", ""),
        "selected_track": r.get("selected_track", ""),
        "analyzed_at": r.get("analyzed_at", ""),
        "note_count": r.get("note_count", 0),
    } for r in records])


@app.route("/api/history/<record_id>")
def history_detail(record_id):
    records = load_history()
    for r in records:
        if r["id"] == record_id:
            return jsonify(r)
    return jsonify({"error": "not found"}), 404


@app.route("/api/history/<record_id>", methods=["DELETE"])
def history_delete(record_id):
    records = load_history()
    records = [r for r in records if r["id"] != record_id]
    save_history(records)
    return jsonify({"ok": True})


@app.route("/api/stream/<task_id>")
def stream(task_id):
    if task_id not in _tasks:
        return jsonify({"error": "task not found"}), 404
    tq = _tasks[task_id]

    def generate():
        while True:
            try:
                msg = tq.q.get(timeout=30)
                yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
                if msg["type"] in ("done", "error"):
                    break
            except queue.Empty:
                yield 'data: {"type":"ping"}\n\n'

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    print("=" * 50)
    print("  达人分析系统启动中...")
    print("  访问 http://localhost:5000")
    print("=" * 50)
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5001)
    a = ap.parse_args()
    print(f"  访问 http://localhost:{a.port}")
    app.run(host="0.0.0.0", port=a.port, debug=False, threaded=True)
