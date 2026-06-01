# KOL Insight

> 面向小红书新人博主的内容深度分析平台。
> 输入一个对标达人主页链接，几分钟内拆出爆款逻辑、表达结构、视觉体系、赛道适配度，并直接给出可复用的创作建议。

KOL Insight 把"看十几篇笔记 → 摸索人设 / 选题 / 文案规律 → 判断该不该照搬"这套耗时的人工拆解流程，压缩成一次自动采集 + 千问多模态分析。基础分析给你四张高密度卡片（达人画像、内容总结、创作建议、赛道适配），深度分析给你一份十章节、含视觉证据和跨赛道改造示例的 Markdown 报告。

## 目录

- [项目简介](#项目简介)
- [功能亮点](#功能亮点)
- [界面与交互](#界面与交互)
- [技术栈](#技术栈)
- [项目结构](#项目结构)
- [快速开始](#快速开始)
- [配置](#配置)
- [使用流程](#使用流程)
- [API](#api)
- [深度报告章节](#深度报告章节)
- [开发与调试](#开发与调试)
- [常见问题](#常见问题)
- [注意事项](#注意事项)
- [License](#license)

## 项目简介

新人博主想"对标爆款"时，往往要花几小时手动浏览达人主页、整理标题套路、揣摩视觉规律，再纠结"这个赛道我学得动吗"。市面上的千瓜、新红、灰豚等工具偏向商业投放数据，付费门槛高，且不会告诉新人"该学什么、不该学什么"。

KOL Insight 把光打在新人博主这群被忽视的用户身上：

- 链路极简：输入主页链接 → 选择采集数量 → 等结果
- 重点拆爆款可复用逻辑：标题句式、文案结构、发布节奏、视觉记忆点
- 自动赛道适配：识别达人赛道并与用户自己的赛道做对比，给出"可直接复用 / 需要改造 / 不建议照搬"三类建议
- 跨赛道改造示例：当达人和用户赛道不一致时，把同一套创作逻辑改写成用户赛道的具体落地方案

## 功能亮点

- **达人主页全量采集**：自动获取昵称、粉丝量、简介、近期笔记的封面、标题、正文、话题标签、互动数据、发布时间与笔记类型
- **多赛道动态适配**：内置美妆、护肤、教育、职场、科技数码、商业财经、出行旅游等 27 个赛道，用户可选目标赛道驱动整份报告的角度
- **千问深度分析报告**：基于多模态 Chat Completions API 生成十章节 Markdown 报告，覆盖人设定位、内容主题、语言风格、粉丝偏好、标题特征、文案结构、发布规律、视觉体系深度分析、赛道适配性分析、针对性创作优化建议
- **结构化基础分析**：前端把千问返回的 JSON + 本地规则分析合并渲染成 PROFILE / SUMMARY / CREATION ADVICE / ADAPTATION 四张高密度卡片
- **实操建议优先**：所有结论都落地为"新人可直接套用 / 规避"的具体方法，标题模板从达人真实标题里抽取代表性句式而非占位符
- **流式进度推送**：后端通过 SSE 推送采集和生成状态，前端展示实时日志、骨架屏与进度条
- **本地历史记录**：所有分析结果写入 `history.json`，30 天内同一主页复用缓存数据，新分析可手动跳过缓存

## 界面与交互

主要 UI 细节都在 `index.html` 单文件里实现。常用的设计点：

- **L 型基础分析布局**：四大板块以"左 1 + 右 2 + 下通栏"网格排布，左右两栏底部强制对齐，整体一屏可见
- **粉丝偏好高亮块**：02 内容总结里以红底白字 callout 突出"粉丝更买账什么内容"，全部子元素强制白字保证对比度
- **杂志式 02 SUMMARY**：6 个内容总结点按重要性以不等高 grid-template-areas 排版，图文/视频占比走 inline 大数字，主题 TOP3 走渐变进度条
- **卡片点击放大**：任意一张基础分析卡片可点击放大到模态视图，弹窗内自动恢复宽屏 3-4 列布局并解除文本省略
- **深度报告中文章节编号**：CSS `@counter-style deep-cjk` 自动为 h2 注入 `一、` 到 `十、` 编号，JS 同步剥掉 markdown 里已有的 `01.` / `一、` 前缀避免双重编号
- **章节跳转 TOC**：深度报告顶部自动生成红色虚线胶囊条，列出全部 10 章节，点击平滑滚动到位
- **生成中骨架屏**：千问输出前预渲染 10 段骨架占位（标题 + 副标题 + 三条 shimmer 动画文本行）
- **响应式适配**：1024px 断点自动收敛右栏内部网格，720px 进一步收单列

## 技术栈

- 前端：原生 HTML / CSS / JavaScript 单文件应用（`index.html`）
- 后端：Python 3.10+ / Flask + Server-Sent Events
- 采集：Playwright + `@blueedtech/redbook` 命令行
- LLM：通义千问 / DashScope，OpenAI-compatible Chat Completions API
- 数据存储：本地 JSON（`history.json`）

## 项目结构

```text
.
├── index.html              # 主前端单页应用 (UI / 渲染 / 客户端 JS)
├── landing.html            # 项目落地页 / 产品介绍
├── server.py               # Flask 后端服务与 SSE 任务流
├── analysis_engine.py      # 规则分析 + Prompt 构建 + 报告合并
├── llm_client.py           # 千问 / DashScope API 客户端
├── xhs_crawler.py          # Playwright 登录与笔记主页采集
├── xhs_analyze.py          # 早期 / 命令行分析脚本
├── refresh_xhs_cookies.py  # 手动刷新小红书 cookie
├── note_links.txt          # 笔记链接样本
├── history.json            # 本地分析历史 (不提交)
├── xhs_cookies.json        # 小红书登录态 (绝对不提交)
└── .env                    # 本地密钥配置 (绝对不提交)
```

## 快速开始

如果环境已经配置好，三行起跑：

```bash
cd /Users/cherishlin/Documents/KOL
pip install flask playwright openai && playwright install chromium && npm install -g @blueedtech/redbook
python server.py
```

打开 http://127.0.0.1:5001/，输入达人主页链接，选赛道，点开始分析。

### 完整环境要求

- Python 3.10+
- Node.js / npm（用于 `@blueedtech/redbook` 采集命令）
- Chromium 浏览器环境（由 Playwright 安装）
- 可用的小红书登录态（首次运行会弹窗手动登录）
- DashScope / Qwen API Key（可选；不配置时回退到规则分析，但深度报告质量明显下降）

### 详细安装

```bash
cd /Users/cherishlin/Documents/KOL

# 1. 建议使用虚拟环境
python -m venv .venv
source .venv/bin/activate

# 2. Python 依赖
pip install flask playwright openai

# 3. 浏览器内核
playwright install chromium

# 4. 小红书采集命令 (全局安装)
npm install -g @blueedtech/redbook
```

## 配置

在项目根目录创建 `.env`：

```env
# 千问 / DashScope (推荐配置)
DASHSCOPE_API_KEY=sk-your-api-key
DASHSCOPE_BASE_URL=https://dashscope-intl.aliyuncs.com/compatible-mode/v1
QWEN_MODEL=qwen3-vl-plus
QWEN_MAX_TOKENS=24000

# 小红书采集行为
XHS_USE_SAVED_COOKIES=1
XHS_PERSIST_LOGIN_COOKIES=1
XHS_HEADLESS=0
```

国内 DashScope 可按需切换 base URL：

```env
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
```

`QWEN_MAX_TOKENS` 决定深度报告的最大长度，建议 `>= 16000`；如果发现报告被截断，调高这个值或换用上下文窗口更大的模型。

### 安全提示

`.env`、`xhs_cookies.json`、`history.json` 都可能包含敏感信息或个人数据。**提交到 GitHub 前请加入 `.gitignore`**：

```gitignore
.env
history.json
xhs_cookies.json
xhs_cookies.*.json
*.backup.*
__pycache__/
.pycache/
.DS_Store
```

## 使用流程

启动后端：

```bash
cd /Users/cherishlin/Documents/KOL
python server.py
# 也可以指定端口
python server.py --port 5001
```

默认访问 http://127.0.0.1:5001/。

1. 在主页表单里粘贴小红书达人主页链接（`https://www.xiaohongshu.com/user/profile/...`）
2. 选择目标赛道（与你自己想做的方向一致），或选"无"让系统只做通用分析
3. 选择采集数量（推荐 10-20 条）和是否"真实爬取最新数据，跳过历史缓存"
4. 点击「开始分析」
5. 首次运行：浏览器会弹出小红书登录窗口，手动登录一次后 cookie 会被保存
6. 等待笔记采集 → 千问深度分析 → 报告渲染完成（深度 tab 会先展示骨架屏）
7. 查看基础分析四卡 + 切换到「深度分析报告」tab 查看千问完整十章节报告

## API

| 方法 + 路径 | 说明 |
| --- | --- |
| `GET /` | 返回前端页面 |
| `GET /api/constants` | 返回支持的赛道列表 |
| `GET /api/health` | 健康检查 |
| `POST /api/analyze` | 创建分析任务，返回 `task_id` |
| `GET /api/stream/<task_id>` | 通过 SSE 接收任务进度（日志、笔记、深度报告生成状态、最终结果） |
| `GET /api/history` | 返回历史分析列表 |
| `GET /api/history/<record_id>` | 返回单条历史详情 |
| `DELETE /api/history/<record_id>` | 删除单条历史 |

`POST /api/analyze` 请求示例：

```json
{
  "profile_url": "https://www.xiaohongshu.com/user/profile/xxxx",
  "limit": 10,
  "track": "教育",
  "force_refresh": true
}
```

返回：

```json
{ "task_id": "1710000000000" }
```

## 深度报告章节

千问深度分析报告严格按以下 10 个章节顺序输出：

1. 人设定位
2. 内容主题
3. 语言风格
4. 粉丝偏好
5. 标题特征
6. 文案结构
7. 发布规律
8. 视觉体系深度分析（图片 / 视频专属）
9. 赛道适配性分析 & 可复用创作逻辑（核心重点）
10. 针对性创作优化建议

每个章节遵循三级层级：

- **L1** `## 章节名`（前端 CSS counter 自动注入 `一、` 到 `十、` 中文编号）
- **L2** `### N. 要点名`（黑色加粗，每章内 N 从 1 重新开始）
- **L3** `- 分类名：具体描述`（无序点列表，不再使用任何数字编号，避免重复嵌套）

第 9 章是全文核心：当达人赛道与用户赛道不一致时，必须给出"原内容 → 用户赛道"的改造示例，覆盖主题、视觉元素、文案话术三个维度。第 10 章末尾输出最终结论：适合全面模仿 / 部分借鉴 / 仅参考思路 / 不建议模仿，附 3-5 步执行优先级。

## 开发与调试

Python 语法检查：

```bash
PYTHONPYCACHEPREFIX=/tmp/kol-pycache python -m py_compile analysis_engine.py llm_client.py server.py
```

前端脚本语法检查（提取所有 `<script>` 后用 node `vm` 解析）：

```bash
node -e "const fs=require('fs'),vm=require('vm'); const html=fs.readFileSync('index.html','utf8'); const scripts=[...html.matchAll(/<script[^>]*>([\\s\\S]*?)<\\/script>/gi)].map(m=>m[1]).filter(s=>s.trim()); scripts.forEach((s,i)=>new vm.Script(s,{filename:'index.html#script'+(i+1)})); console.log('scripts ok:', scripts.length);"
```

HTML / CSS 简单校验（Python）：

```bash
python3 -c "
from html.parser import HTMLParser
class V(HTMLParser):
    def __init__(self): super().__init__(); self.stack=[]; self.err=[]
    def handle_starttag(self,t,a):
        if t not in {'meta','link','br','hr','img','input'}: self.stack.append(t)
    def handle_endtag(self,t):
        if self.stack and self.stack[-1]==t: self.stack.pop()
        else: self.err.append((t,self.getpos()))
v=V(); v.feed(open('index.html').read())
print('errors:', v.err if v.err else 'none', '| unclosed:', v.stack if v.stack else 'none')
"
```

## 常见问题

**前端改了但页面看起来还是旧的**
浏览器在缓存 HTML / CSS / JS。`server.py` 的 `/` 路由已经发送 `Cache-Control: no-store`，但旧版本可能已被强缓存。请用 `Cmd + Shift + R`（Mac）或 `Ctrl + Shift + R`（Win）硬刷新一次。

**改了 `analysis_engine.py` 的 prompt 但 LLM 输出没变**
Flask 在启动时一次性 import 模块，运行中改 Python 文件不会自动生效。需要 `Ctrl + C` 停掉服务并重新 `python server.py`。

**深度报告依然只显示几个章节**
历史记录 (`history.json`) 里的 `llm_markdown` 是旧 prompt 生成的内容，重新打开历史会展示旧报告。请勾选"真实爬取最新数据，跳过历史缓存"重新跑一次分析；新跑的报告会用最新 prompt。

**深度报告被截断**
调高 `QWEN_MAX_TOKENS`（建议 `>= 24000`），或换上下文窗口更大的千问模型，例如 `qwen3-vl-plus`。

**没有体现目标赛道**
前端请求里的 `track` 字段可能为空。在表单里明确选一个赛道，并检查后端日志是否成功调用千问。如果只配置了规则分析（没有 API Key），赛道适配会用本地规则给出，质量较低。

**采集失败 / cookie 失效**
跑 `python refresh_xhs_cookies.py` 手动刷新；或者把 `XHS_USE_SAVED_COOKIES=0` 设进 `.env` 强制每次新登录。

**点击卡片没有弹窗**
弹窗依赖 `attachCardModalHandlers()` 在 `renderReport()` 之后绑定。如果是从历史记录加载的旧报告，确保前端 JS 已经更新（同样需要硬刷新清缓存）。

## 注意事项

- 本项目仅用于内容研究、账号对标与创作策略分析，请遵守小红书平台规则
- 采集能力依赖小红书页面结构、登录态、网络环境与 `redbook` 命令可用性，平台更新可能导致采集失败
- 千问 API 按 token 计费，深度报告单次约 8K-16K token；本地调试建议先用较小 `limit`（5-8 条笔记）验证流程
- `history.json` 会无限增长，长期使用建议定期清理或加入归档逻辑

## License

未指定。发布到 GitHub 前建议补充许可证，例如 MIT、Apache-2.0 或私有项目说明。
