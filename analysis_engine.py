"""
Lightweight content analysis engine for XHS creator benchmarking.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
import json
import re
from typing import Any


TRACK_CATEGORIES = [
    "美妆", "护肤", "个人护理", "母婴", "时尚", "美食", "家居家装", "影视综资讯",
    "运动健身", "宠物", "文化艺术", "兴趣爱好", "生活记录", "教育", "职场", "情感",
    "摄影", "游戏", "科技数码", "出行旅游", "音乐", "搞笑", "健康养生", "汽车",
    "婚嫁", "商业财经", "素材", "无（不知道做什么赛道）",
]

STYLE_TAGS = [
    "干货教程", "清单整理", "亲切陪伴", "真实体验", "情绪共鸣", "犀利观点",
    "专业科普", "种草推荐", "避坑提醒", "生活记录", "幽默吐槽", "故事叙事",
]

CONFIDENCE_HIGH = "高"
CONFIDENCE_MID = "中"
CONFIDENCE_LOW = "低"


def to_num(value: Any) -> float:
    text = str(value or "").strip().replace(",", "")
    if not text or text == "-":
        return 0.0
    try:
        if "亿" in text:
            return float(text.replace("亿", "")) * 100_000_000
        if "万" in text:
            return float(text.replace("万", "")) * 10_000
        return float(text)
    except ValueError:
        return 0.0


def fmt_num(value: float) -> str:
    if value >= 10000:
        return f"{value / 10000:.1f}万"
    return f"{int(round(value)):,}"


def confidence(note_count: int, evidence_count: int = 0) -> str:
    if note_count >= 12 and evidence_count >= 3:
        return CONFIDENCE_HIGH
    if note_count >= 8 or evidence_count >= 2:
        return CONFIDENCE_MID
    return CONFIDENCE_LOW


def normalize_note(raw: dict, index: int | None = None) -> dict:
    user = raw.get("user", {}) or {}
    interact = raw.get("interact_info", {}) or {}
    tags = raw.get("tags")
    if tags is None:
        tags = [t.get("name", "") for t in raw.get("tag_list", []) if t.get("name")]

    # 提取图片列表
    images = []
    raw_images = raw.get("images_list") or raw.get("image_list") or []
    if raw_images:
        for img in raw_images:
            if isinstance(img, dict):
                img_url = (img.get("url") or
                          img.get("url_default") or
                          img.get("url_origin") or
                          img.get("url_large") or
                          img.get("url_small"))
                if img_url:
                    images.append(img_url)
                info_list = img.get("info_list", [])
                if info_list and isinstance(info_list, list):
                    for info_item in info_list:
                        if isinstance(info_item, dict):
                            info_url = (info_item.get("url") or
                                       info_item.get("image") or
                                       info_item.get("url_default"))
                            if info_url and info_url not in images:
                                images.append(info_url)

    video_url = ""
    video_info = raw.get("video", {})
    if video_info and isinstance(video_info, dict):
        video_url = video_info.get("url") or video_info.get("stream", {}).get("url", "")

    cover_url = (raw.get("cover_url") or
                raw.get("image") or
                raw.get("cover", {}).get("url") if isinstance(raw.get("cover"), dict) else "")
    if not cover_url and images:
        cover_url = images[0]

    return {
        "index": index or raw.get("index") or 0,
        "title": raw.get("title", ""),
        "desc": raw.get("desc", ""),
        "type": raw.get("type", "normal"),
        "liked": raw.get("liked", interact.get("liked_count", "-")),
        "collected": raw.get("collected", interact.get("collected_count", "-")),
        "comment": raw.get("comment", interact.get("comment_count", "-")),
        "url": raw.get("url", raw.get("_url", "")),
        "tags": [t for t in tags if t],
        "author": raw.get("author", user.get("nickname", "")),
        "author_id": raw.get("author_id", user.get("user_id", "")),
        "avatar": raw.get("avatar", user.get("avatar", "")),
        "publish_time": raw.get("publish_time", raw.get("time", "")),
        "cover_url": cover_url,
        "images": images,
        "video_url": video_url,
    }


def normalize_notes(raw_notes: list[dict]) -> list[dict]:
    ok_notes = [n for n in raw_notes if "error" not in n and n.get("title")]
    return [normalize_note(note, idx + 1) for idx, note in enumerate(ok_notes)]


def find_recent_cache(records: list[dict], profile_url: str) -> dict | None:
    now = datetime.now()
    for record in records:
        if record.get("profile_url") != profile_url:
            continue
        analyzed_at = record.get("analyzed_at", "")
        try:
            created = datetime.strptime(analyzed_at, "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if now - created <= timedelta(days=30) and record.get("note_count", 0) >= 5:
            return record
    return None


def build_ai_prompt(notes: list[dict], selected_track: str) -> str:
    # Prompt 必须使用全量笔记文本，不截断 desc，避免赛道适配和案例证据丢失。
    full_notes = []
    for n in notes:
        copy = n.copy()
        full_notes.append(copy)

    payload = {
        "selected_track": selected_track or "未提供赛道信息",
        "track_categories": TRACK_CATEGORIES,
        "style_tags": STYLE_TAGS,
        "notes": full_notes,
    }

    # 根据用户是否提供赛道动态生成指令
    if selected_track and selected_track != "未提供赛道信息":
        track_instruction = f"""
用户自己的赛道是：**{selected_track}**。你需要从提供的笔记数据中自动识别这个对标达人的主要赛道（通过 tags、标题、内容等）。然后：
- **如果达人赛道 == 用户赛道**：在报告中重点分析「同赛道深度拆解与精细化复用」，不需要给出跨赛道改造示例。所有的可复用创作逻辑直接以用户赛道为例进行说明。
- **如果达人赛道 != 用户赛道**：必须在「九、赛道适配性分析 & 可复用创作逻辑」中，明确给出**从达人赛道迁移到用户赛道（{selected_track}）的具体改造示例**。改造示例应覆盖：
  * 原内容主题 → 改造为适用于 {selected_track} 的 XX 主题
  * 视觉元素如何替换（例如背景、道具、色调等）
  * 文案话术如何调整
  示例格式（以下几句仅为格式示例，请用真实内容替换以下具体内容）：
  > 原内容：“XXXX” → 改造为“【你的赛道相关主题】｜吸引目标用户的卖点”
  > 视觉调整：XXXX改为“【赛道相关的画面元素】”，背景从XX换为“【赛道相关的场景】”
  > 话术替换：“XXXX” → “【赛道用户关心的关键词】”
  请确保示例中的目标赛道严格使用用户提供的 `{selected_track}`，不要自行编造其他赛道。
"""
    else:
        track_instruction = """
用户未提供自己的赛道。报告中请仅分析达人的通用创作逻辑，不给出具体的赛道改造示例。
"""

    target_track_label = selected_track if (selected_track and selected_track != "未提供赛道信息" and not selected_track.startswith("无")) else "未提供"

    system_prompt = f"""你是小红书专属新人博主对标分析智能分析师。你的核心功能是帮助新人博主深度拆解对标达人账号，学习优秀创作逻辑、适配自身赛道，快速掌握爆款创作方法、规避踩坑点。

根据提供的笔记全部数据（完整文本、图片、视频画面、封面视觉、数据表现等），生成一份**赛道专属、可直接复用的达人对标深度分析报告**。

{track_instruction}

## 报告要求

- 全面覆盖文案 + 视觉（图片/视频）双维度拆解
- 使用 Markdown 格式，**严格遵循三级层级结构**（前端会自动渲染中文章节编号，请绝对不要在 L1 章节标题文本前再加"一、""01""1."等任何编号前缀）：

  **L1 一级章节标题（用 `## 章节名` 开头，不带任何编号前缀，必须严格按以下顺序输出全部 11 个章节）：**
  1. `## 人设定位`
  2. `## 内容主题`
  3. `## 语言风格`
  4. `## 粉丝偏好`
  5. `## 标题特征`
  6. `## 文案结构`
  7. `## 发布规律`
  8. `## 近一月笔记情绪及舆论分析`
  9. `## 视觉体系深度分析（图片/视频专属）`
  10. `## 赛道适配性分析 & 可复用创作逻辑（核心重点）`
  11. `## 针对性创作优化建议`

  **L2 二级要点标题（用 `### N. 要点名` 开头, N 是数字, 每个 L1 章节内 N 从 1 重新开始）：**
  - 示例：`### 1. 核心人设`，`### 2. 视觉风格`，`### 3. 行业地位与差异化`
  - L2 标题后不要紧跟一个数字开头的列表（避免出现"1. 核心人设：1. xxx"的二次编号嵌套）

  **L3 三级具体表现（必须用 `- ` 无序列表展开，每条以"分类名：内容"或直接陈述句开头，绝不再用任何数字编号）：**
  - 示例：`- 核心人设：真实感强的"成长型大学生 / 准研究生"，主线清晰`
  - 示例：`- 证据支撑：笔记 1 标题"30 天速成预推免" + 封面手持 SISU 录取通知书`
  - 示例：`- 新人可复用点：直接采用「真实身份 + 阶段性目标」组合人设，搭配具体结果（录取 / 入职 / 达成）`

- 每个章节顺序与编号必须严格保持上述顺序，**不能省略任何一个章节，不能合并章节，不能为空**；每章至少 2-4 个 L2 要点 + 3-6 条 L3 具体表现。
- 第 8 章必须包含「数据支撑 + 案例分析 + 优化方向」三个 L2 要点，结合近一月样本标题、正文情绪词、评论/点赞/收藏表现推断舆论走向；没有评论原文时必须说明依据来自互动数据和正文语气，不得空泛。
- 重点结论用 `**加粗**`，关键数据用 `**XX%**`、`**N.N 万**` 等直接标出；可使用 `> blockquote` 突出改造示例或关键引用。
- 严禁输出 `XXXX`、`XX主题`、`【你的赛道相关主题】`、`待补充`、`示例占位` 等占位符。所有建议必须替换成基于本次笔记和用户赛道（{target_track_label}）的具体表达。

## 强制核心分析要求

### 1. 核心定位：聚焦新人学习对标
- 所有分析内容**必须服务于新人博主学习、借鉴、落地创作**。
- 摒弃无效空泛分析，每个结论都必须落地为「新人可直接套用/规避」的具体方法。

### 2. 强化图片/视频全维度视觉分析
- 重点拆解笔记视觉内容，包括但不限于：**封面构图、封面文案配色、视频画面色调、拍摄角度、布景风格、剪辑节奏、图文排版、滤镜风格、主体呈现形式、视觉记忆点**等。
- 每一项视觉分析必须附带**图片/视频画面实景证据**（点名第几条笔记的封面 / 画面）。

### 3. 重点输出赛道专属可复用创作逻辑（全文核心）
- **结合用户自身所属赛道（{target_track_label}）和对标达人赛道做双向对比**，精准区分同赛道适配点和跨赛道不适配点。
- 清晰拆分：
  - ✅ 可直接照搬复用的创作逻辑
  - ⚠️ 可微调借鉴的内容
  - ❌ 绝对不能照搬的内容
- **当达人赛道与用户赛道不同时**，必须明确告知：人设、内容、视觉、话术、风格中哪些适配自身赛道、哪些水土不服、如何改造适配。改造示例必须使用用户赛道（{target_track_label}）作为目标。

### 4. 全章节实证化要求
- 所有分析结论**必须附带具体证据**：笔记原文、数据表现、图片视觉元素、视频画面细节、排版样式、发布时间规律等。**杜绝空口总结**。

### 5. 最终综合结论
- 在「针对性创作优化建议」章节末尾输出完整对标结论：**适合全面模仿 / 部分借鉴 / 仅参考思路 / 不建议模仿**，结合用户自身赛道说明核心理由，并给出新人落地执行优先级（按"先做什么 → 再做什么"列出 3-5 步）。

## 严格输出约束
- 只能从给定赛道分类表中选择达人赛道，禁止自创赛道。
- 只能从给定风格标签表中选择语言风格，禁止自创风格标签。
- 不要在 markdown 报告中出现"置信度"字段或"置信度: 高 / 中 / 低"等文本。
- Temperature 按 0.3 的严谨分析风格输出，不要夸张、不要幻觉。
- 不要输出乱码、不可见控制字符、未闭合 JSON、Markdown 代码围栏或多余解释。

## 输出格式要求

必须严格输出一个合法的 JSON 对象，不要有任何前后缀文本，格式如下：
{{
  "markdown_report": "完整的 11 章节 Markdown 报告内容",
  "content_summary": {{
    "persona": {{"value": "针对该博主的具体人设定位"}},
    "fan_preference": {{"summary": "针对该博主粉丝偏好的具体判断"}},
    "visual_style": {{"value": "针对该博主封面/视频/图文的具体视觉判断"}}
  }},
  "creation_advice": {{
    "pain_points": ["受众痛点：必须针对用户赛道和该博主样本给出，例如教育赛道可写传统教学枯燥、缺乏互动，但必须结合样本改写"],
    "title_templates": ["具体标题句式，不允许占位符"],
    "copy_template": ["具体文案结构建议，不允许占位符"],
    "traffic_phrases": ["具体互动话术，不允许占位符"],
    "topic_directions": ["针对用户赛道的具体选题方向"]
  }},
  "adaptation": {{
    "detected_creator_track": "从赛道分类表中选择的达人赛道",
    "selected_track": "{target_track_label}",
    "track_match": "高/中/低/未提供赛道信息",
    "style_match": "高/中/低",
    "track_match_reason": "必须明确解释为什么适配或不适配用户选择的 {target_track_label}",
    "direct_reuse": ["可以直接复用的具体做法"],
    "needs_rework": ["迁移到 {target_track_label} 时必须改造的具体做法"],
    "should_learn": ["应该学习的具体内容"],
    "should_avoid": ["不建议照搬的具体内容"],
    "conclusion": "适合模仿/部分借鉴/仅参考思路/不建议模仿"
  }}
}}

**重要**：
- 报告内容中的**双引号** `"` 必须使用反斜杠转义，写作 `\\"`。
- 换行符必须写作 `\\n`。
- 报告必须**完整包含十一个章节**，不能省略或合并任何章节；任何章节都不可为空。
- 请确保生成的 JSON 是有效的，不要包含任何注释或额外字段。
- 只输出这一行 JSON，不要有任何前缀或后缀文本。

开始生成。
"""

    image_hint = "\n\n注意：本次分析同时附带了笔记预览图（最多每条 2 张），请在分析「视觉体系深度分析」章节时参考这些图片画面，并在结论中点名第几条笔记的画面证据。\n"
    return system_prompt + image_hint + json.dumps(payload, ensure_ascii=False)


def infer_track(notes: list[dict]) -> str:
    text = " ".join(
        [n.get("title", "") + " " + n.get("desc", "") + " " + " ".join(n.get("tags", [])) for n in notes]
    )
    keyword_map = {
        "教育": ["学习", "课程", "老师", "考试", "报告", "论文", "答疑"],
        "职场": ["工作", "职场", "简历", "面试", "职业", "就业"],
        "美食": ["吃", "菜", "饭", "餐厅", "食谱", "烘焙"],
        "美妆": ["妆", "口红", "粉底", "眼影", "化妆"],
        "护肤": ["护肤", "精华", "面霜", "敏感肌", "防晒"],
        "运动健身": ["健身", "减脂", "训练", "跑步", "瑜伽"],
        "科技数码": ["AI", "手机", "电脑", "数码", "软件"],
        "商业财经": ["商业", "创业", "投资", "财经", "市场"],
        "出行旅游": ["旅行", "旅游", "攻略", "酒店", "机票"],
        "情感": ["情绪", "关系", "恋爱", "婚姻", "分手"],
    }
    scores = {
        track: sum(text.lower().count(word.lower()) for word in words)
        for track, words in keyword_map.items()
    }
    best, score = max(scores.items(), key=lambda item: item[1])
    return best if score > 0 else "生活记录"


def pick_style(notes: list[dict]) -> list[dict]:
    samples = [
        (n.get("title", "") + " " + n.get("desc", "")).strip()
        for n in notes
        if (n.get("title") or n.get("desc"))
    ]
    text = " ".join(samples)
    rules = [
        ("干货教程", ["教程", "方法", "步骤", "怎么", "攻略", "注意"]),
        ("清单整理", ["合集", "清单", "整理", "汇总", "必备"]),
        ("真实体验", ["我", "亲测", "真实", "体验", "踩过"]),
        ("避坑提醒", ["避坑", "不要", "注意", "千万", "误区"]),
        ("专业科普", ["研究", "数据", "指标", "原理", "报告"]),
        ("情绪共鸣", ["焦虑", "治愈", "崩溃", "开心", "难过"]),
        ("种草推荐", ["推荐", "好用", "值得", "入手", "分享"]),
        ("生活记录", ["日常", "记录", "今天", "生活", "vlog"]),
        ("幽默吐槽", ["哈哈", "离谱", "吐槽", "笑死"]),
        ("犀利观点", ["为什么", "本质", "真相", "反思"]),
    ]
    hits = []
    for tag, words in rules:
        score = sum(text.count(word) for word in words)
        if score:
            evidence = next((s[:80] for s in samples if any(word in s for word in words)), "")
            hits.append({"tag": tag, "evidence": evidence, "score": score})
    if not hits:
        evidence = samples[0][:80] if samples else "样本正文不足，暂按轻量内容记录判断"
        hits = [{"tag": "生活记录", "evidence": evidence, "score": 1}]
    return sorted(hits, key=lambda item: -item["score"])[:3]


def title_templates(notes: list[dict]) -> list[str]:
    """从达人的真实标题里抽取代表性句式，避免输出 {占位符} 模版字符串。"""
    titles = [n.get("title", "").strip() for n in notes if n.get("title")]
    if not titles:
        return [
            "用数字 + 结果承诺降低阅读门槛（例：3 步讲清一个高频问题）",
            "在标题前加目标人群标签（例：新人 / 学生 / 上班族）",
            "用避坑 / 注意 / 千万制造紧迫感",
        ]
    examples: list[str] = []
    seen: set[str] = set()

    def add(prefix: str, sample: str) -> None:
        if not sample:
            return
        key = sample[:40]
        if key in seen:
            return
        seen.add(key)
        examples.append(f"{prefix}：{sample}")

    # 数字钩子句式
    for title in titles:
        if re.search(r"\d", title):
            add("数字钩子句式", title)
            break
    # 方法 / 教程句式
    for title in titles:
        if any(k in title for k in ("怎么", "如何", "方法", "教程", "攻略", "步骤")):
            add("方法论句式", title)
            break
    # 避坑 / 注意句式
    for title in titles:
        if any(k in title for k in ("避坑", "注意", "不要", "千万", "踩坑", "误区")):
            add("避坑提醒句式", title)
            break
    # 清单 / 合集句式
    for title in titles:
        if any(k in title for k in ("清单", "合集", "汇总", "必备", "整理")):
            add("清单整理句式", title)
            break
    # 体验 / 测评句式
    for title in titles:
        if any(k in title for k in ("亲测", "实测", "体验", "测评", "对比", "踩过")):
            add("亲测体验句式", title)
            break
    # 不足 3 条时, 用高互动的前几条标题填充
    if len(examples) < 3:
        for title in titles:
            if len(examples) >= 3:
                break
            add("高互动标题参考", title)
    return examples[:3]


def deep_merge_dict(target: dict, source: dict) -> dict:
    """Recursively merge non-empty LLM fields into the rule report."""
    for key, value in source.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            deep_merge_dict(target[key], value)
        else:
            target[key] = value
    return target


def build_report(notes: list[dict], selected_track: str = "", creator: dict | None = None,
                 llm_analysis: dict | None = None) -> dict:
    creator = creator or {}
    note_count = len(notes)
    likes = [to_num(n.get("liked")) for n in notes]
    collects = [to_num(n.get("collected")) for n in notes]
    comments = [to_num(n.get("comment")) for n in notes]
    ratios = [collects[i] / likes[i] for i in range(note_count) if likes[i] > 0]
    avg_like = sum(likes) / note_count if note_count else 0
    avg_collect = sum(collects) / note_count if note_count else 0
    avg_comment = sum(comments) / note_count if note_count else 0
    avg_ratio = sum(ratios) / len(ratios) if ratios else 0
    video_count = sum(1 for n in notes if n.get("type") == "video")
    image_count = note_count - video_count
    tag_counter = Counter(tag for n in notes for tag in n.get("tags", []))
    top_tags = tag_counter.most_common(8)
    theme_total = sum(c for _, c in top_tags[:5]) or 1
    themes = [
        {"name": tag, "ratio": f"{count / theme_total:.0%}", "count": count}
        for tag, count in top_tags[:5]
    ]
    style_hits = pick_style(notes)
    inferred_track = infer_track(notes)
    track_status = selected_track or "未提供赛道信息"
    selected_valid = selected_track in TRACK_CATEGORIES and not selected_track.startswith("无")
    track_match = "未提供赛道信息"
    if selected_valid:
        track_match = "高" if selected_track == inferred_track else "中" if tag_counter else "低"
    fan_type = "高藏型" if avg_ratio >= 0.35 else "高赞型"
    top_by_like = sorted(notes, key=lambda n: to_num(n.get("liked")), reverse=True)[:3]
    top_by_collect = sorted(notes, key=lambda n: to_num(n.get("collected")), reverse=True)[:3]
    conf = confidence(note_count, len(top_tags))
    style_conf = confidence(note_count, len(style_hits))
    persona_role = "专业型分享者" if any(s["tag"] in ("专业科普", "干货教程") for s in style_hits) else "陪伴型分享者"
    persona = f"{inferred_track}方向的{persona_role}，以{style_hits[0]['tag']}口吻拆解新人可照抄的经验"
    structure = [
        {"part": "开场钩子", "ratio": "15%", "method": "用问题、结果或提醒快速说明读者收益"},
        {"part": "主体展开", "ratio": "65%", "method": "按步骤、清单或案例组织信息"},
        {"part": "收束互动", "ratio": "20%", "method": "补充注意事项，引导收藏、评论或私信"},
    ]
    if avg_ratio >= 0.35:
        preference = "粉丝更买账可保存、可复用、能降低试错成本的内容。"
    else:
        preference = "粉丝更买账标题直给、情绪反馈快、阅读成本低的内容。"
    learn = [
        f"学习其{style_hits[0]['tag']}表达，把每篇笔记压成一个明确问题和一个可执行答案",
        "复用高频标题里的结果承诺、注意事项、清单感",
        "保留高收藏内容中的步骤化信息密度",
    ]
    direct_reuse = [
        f"复用其{style_hits[0]['tag']}表达节奏，但把主题落到{track_status}用户的具体问题",
        "保留标题中的结果承诺、清单感和低理解成本表达",
    ]
    needs_rework = [
        f"将选题关键词、场景、道具和案例全部替换为{track_status}语境",
        f"补充{track_status}受众的痛点、学习成本、行动路径和反馈机制",
    ]
    avoid = [
        "不要照搬对方具体身份、履历或私域话术",
        "样本互动低的主题先做小规模测试，不直接批量复刻",
    ]
    if track_match == "低":
        conclusion = "不建议模仿"
        downgrade = "降级为学习标题钩子和文案结构，不直接复制选题方向。"
    elif track_match == "中" or track_match == "未提供赛道信息":
        conclusion = "部分借鉴"
        downgrade = "先借鉴表达结构，再用你自己的赛道关键词替换主题。"
    else:
        conclusion = "适合模仿"
        downgrade = ""

    base_report = {
        "meta": {
            "selected_track": track_status,
            "inferred_track": inferred_track,
            "note_count": note_count,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "prompt": build_ai_prompt(notes, selected_track),
            "model_temperature": 0.3,
            "streaming": True,
        },
        "creator_profile": {
            "nickname": creator.get("nickname") or (notes[0].get("author", "未知") if notes else "未知"),
            "avatar": creator.get("avatar") or (notes[0].get("avatar", "") if notes else ""),
            "bio": creator.get("bio") or "暂未从达人主页获得简介",
            "red_id": creator.get("red_id", ""),
            "ip_location": creator.get("ip_location", ""),
            "tags": creator.get("tags", []),
            "following": creator.get("following", ""),
            "fans": creator.get("fans") or "暂未从达人主页获得粉丝量",
            "liked_collected": creator.get("liked_collected", ""),
            "profile_source": creator.get("source", "note_fallback"),
            "note_type_distribution": {"图文": image_count, "视频": video_count},
            "avg_interactions": {
                "liked": fmt_num(avg_like),
                "collected": fmt_num(avg_collect),
                "comment": fmt_num(avg_comment),
            },
            "interaction_ratio": {
                "collect_like_ratio": f"{avg_ratio:.0%}",
                "feature": "工具收藏倾向明显" if avg_ratio >= 0.35 else "即时点赞反馈更明显",
            },
            "confidence": CONFIDENCE_HIGH if creator.get("fans") else conf,
        },
        "content_summary": {
            "persona": {"value": persona, "confidence": style_conf, "evidence": style_hits[0]["evidence"]},
            "themes": {"items": themes, "confidence": confidence(note_count, len(themes))},
            "language_style": {"items": style_hits, "confidence": style_conf},
            "fan_preference": {
                "type": fan_type,
                "summary": preference,
                "liked_examples": [n.get("title", "") for n in top_by_like],
                "collected_examples": [n.get("title", "") for n in top_by_collect],
                "confidence": confidence(note_count, len(top_by_like)),
            },
            "visual_style": {
                "value": "当前采集字段以正文和互动为主，封面细节不足；仅能判断图文/视频分布。",
                "confidence": CONFIDENCE_LOW,
            },
            "title_features": {
                "summary": "标题多用明确对象、问题场景、结果承诺或注意提醒降低理解成本。",
                "templates": title_templates(notes),
                "confidence": confidence(note_count, len(top_by_like)),
            },
            "copy_structure": {"items": structure, "confidence": style_conf},
            "publishing_pattern": {
                "time_preference": "发布时间字段不足，暂不判断具体时段",
                "frequency": f"本次样本共 {note_count} 条，需结合连续采集判断频率",
                "confidence": CONFIDENCE_LOW,
            },
        },
        "creation_advice": {
            "pain_points": [
                f"受众痛点：{track_status}用户需要更低门槛、更有互动感的内容入口",
                "受众痛点：只讲结论容易显得空泛，需要用真实样本和步骤降低信任成本",
            ],
            "title_templates": title_templates(notes),
            "copy_template": structure,
            "traffic_phrases": [
                "需要模板可以评论区说关键词",
                "收藏后按这三个步骤检查自己的内容",
                "新人先照这个结构写一版，再微调语气",
            ],
            "publish_time": "先在 12:00-13:30、19:30-22:30 两个窗口做 A/B 测试",
            "topic_directions": [item["name"] for item in themes] or ["新手问题拆解", "避坑清单", "案例复盘"],
        },
        "adaptation": {
            "detected_creator_track": inferred_track,
            "selected_track": track_status,
            "track_match": track_match,
            "style_match": "高" if style_hits[0]["tag"] in ("干货教程", "清单整理", "真实体验") else "中",
            "track_match_reason": downgrade or f"达人内容可与{track_status}的内容需求建立迁移关系，需结合具体选题二次改写。",
            "conclusion": conclusion,
            "direct_reuse": direct_reuse,
            "needs_rework": needs_rework,
            "should_learn": learn,
            "should_avoid": avoid,
            "downgrade_advice": downgrade,
            "confidence": conf if selected_track else CONFIDENCE_LOW,
        },
        "llm_markdown": None,
    }

    if llm_analysis and isinstance(llm_analysis, dict):
        md = llm_analysis.get("markdown_report")
        if md and isinstance(md, str):
            base_report["llm_markdown"] = md
            base_report["meta"]["llm_enhanced"] = True
        for section in ("content_summary", "creation_advice", "adaptation"):
            if section in llm_analysis and isinstance(llm_analysis[section], dict):
                deep_merge_dict(base_report[section], llm_analysis[section])
        base_report["adaptation"]["selected_track"] = track_status
        if not base_report["adaptation"].get("detected_creator_track"):
            base_report["adaptation"]["detected_creator_track"] = inferred_track

    return base_report
