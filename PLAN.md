# 日语学习项目规划

> **进度（2026-12-26）**：阶段 1 语音服务已完成 ▶ 6 个音色全部验证通过；阶段 2 实质内容已完成 ▶ 五十音 104、JLPT 词汇 7808（N5/N4 中文释义全覆盖）、语法 526（N5/N4 中文讲解全覆盖）、汉字 2383、词典 30 万条、口语 62 条；另已完成轻量 Web 页面（概览/五十音/单词/语法/词典/口语/朗读）。详见 README.md。

## 1. 目标与现状

**目标**：在 `/home/tzc/jp_learning` 下做一个个人日语学习系统，包含两个入口——
- **Web 学习网站**（主要学习工作台）
- **Telegram 学习机器人**（碎片化学习、推送、对话、语音）

两者共享同一套核心逻辑、数据库和语音服务。

**现有资源**

| 类别 | 位置 | 内容 |
|---|---|---|
| 教材/资料 | `user_data/data/`（6.2G） | 标日 6 册、综合日语 1-3、蓝宝书 N1-N5 文法、红宝书 N1-N5 词汇、绿宝书 N3-N5、五十音字帖、日语课程视频（680M）、笔记要点、常用汉字表、日常对话 |
| 词典 | `user_data/data/词典/`（4.1G） | 约 50 本 MDX/MDD：日汉双解、小学馆中日、新明解、大辞林、広辞苑、大辞泉、JMdict、MOJi、发音声调词典、类语词典等 |
| 语音模型 | `tmp/model/`（约 4.7G） | 5 个角色：阿罗娜（日配/中配，v2）、伊吹（v2）、爱丽丝（v2ProPlus）、柚子（v2ProPlus）、圣娅（v2ProPlus），含 GPT/SoVITS 权重、参考音频、标注文本 |
| 普拉娜模型 | `~/developer/plana_chat/voice/models/` | Plana-e15.ckpt、Plana_e16_s208.pth、ref.wav（**拷贝**入本项目，不动原目录） |
| 运行环境 | conda `jp_learning`（Python 3.10，torch 2.6+cu124） | 从 `plana` 克隆出本项目独立环境，不再依赖其他项目（`plana` 保持原样） |
| 参考实现 | `~/developer/plana_chat` | Telegram 长轮询适配器、TTS 推理服务（Unix socket）、音频转 OGG/Opus、进程保活 |
| 硬件 | RTX 4060 Laptop 8G、173G 空闲磁盘 | TTS 约占 1G 显存 |

**已确认的需求决策**
- **学习目标**：零基础 → N5/N4。课程从五十音起步，内容优先导入 N5/N4：标日初级（上/下）、综合日语第 1/2 册、蓝宝书 N5/N4 文法、红宝书 N5-N3 与绿宝书 N3-N5 词汇、五十音字帖与发音；N1/N2/N3 内容在后续阶段补充。
- **Telegram**：新建独立 bot（需你在 BotFather 创建并提供新 token），与 plana_chat 完全隔离。
- **默认音色**：阶段 1 把 6 个音色（阿罗娜日配/中配、伊吹、爱丽丝、柚子、圣娅、普拉娜）全部验证并试听后，由你再定默认；配置支持随时切换。
- **Web**：轻量方案（FastAPI 模板 + HTMX/Alpine），移动端适配。

---

## 2. 总体架构

```
                    ┌──────────────────────────────┐
   浏览器 ────────► │  Web 前端（静态/轻量 SPA）    │
                    └──────────────┬───────────────┘
                                   │ HTTP/JSON
   Telegram ──────►  bot 适配器 ───►│
                    ┌──────────────▼───────────────┐
                    │  共享后端（FastAPI，业务核心）  │
                    │  · 课程/词库/语法/测验/复习    │
                    │  · SRS 调度 · 学习进度/统计    │
                    │  · LLM 辅导/对话/出题          │
                    │  · 词典查询 · 内容检索          │
                    └───────┬──────────────┬────────┘
                            │              │
                  ┌─────────▼─────┐  ┌─────▼─────────────┐
                  │ SQLite + FTS5 │  │  GPT_Sovits 服务   │
                  │ 词典/教材/进度 │  │ (Unix socket,      │
                  └───────────────┘  │  conda jp_learning) │
                                     └────────────────────┘
```

**红线（全程遵守）**
- **不改动任何其他项目的文件**：`~/developer/plana_chat` 等只读取、拷贝，不写入、不修改、不生成文件。
- **不修改 conda `plana` 环境**：项目现已建立独立 conda `jp_learning` 环境（克隆自 plana 后自行安装依赖），所有安装只发生在 `jp_learning` 中。
- 所有新代码、配置、数据、日志都只写在 `/home/tzc/jp_learning` 内（共享的代理/模型等以拷贝方式引入）。

**设计原则**
1. **核心与通道分离**：学习逻辑只在后端实现一次；Web 和 Telegram 都是薄适配层。
2. **TTS 独立进程**：只有它需要 torch，跑在 conda `jp_learning`（OCR 也用它）；其余代码跑在项目自己的 `.venv`（Python 3.12，无 torch）。两者通过 Unix socket 通信，协议沿用 plana_chat 的 `{text, out, lang}`。
3. **资料只读**：`user_data/` 原样保留；抽取、清洗后的结构化数据写入 `ai_data/`，运行时索引写入 `data/`。
4. **可离线、可降级**：LLM 默认 DeepSeek 云端，失败回退本地 Ollama（qwen2.5:14b / 7b）；TTS 全本地。

---

## 3. 目录结构

```
jp_learning/
├── PLAN.md                     # 本规划
├── README.md
├── config.yaml                 # 统一配置（LLM、TTS 角色、路径、端口）
├── .env                        # 密钥（Telegram token、LLM key），不入库
├── user_data/                  # 原始资料（只读）
├── ai_data/                    # 补充资料与处理产物
│   ├── raw/                    # 下载的公开语料（五十音音频、NHK 简易新闻、例句等）
│   ├── processed/              # 结构化 JSONL：词表、语法点、课文单元、例句
│   └── indexes/                # 词典/内容检索索引（可重建）
├── GPT_Sovits/                 # 自包含语音推理（不 import plana_chat）
│   ├── engine/                 # 从 plana_chat/voice/plana_engine 拷贝
│   ├── models/<角色>/           # GPT .ckpt、SoVITS .pth、参考音频、参考文本
│   ├── tts_server.py           # 改造自 plana_tts_server.py：多角色、v2/v2ProPlus
│   └── client.py               # 调用客户端（同步/异步）
├── jp_learning/                # 共享核心包
│   ├── config.py  db.py
│   ├── content/                # 资料抽取与导入（PDF/MDX/docx → DB）
│   ├── dict/                   # 词典查询
│   ├── srs.py                  # 间隔重复调度（FSRS）
│   ├── tutor/                  # LLM 辅导、出题、纠错、场景对话
│   ├── tts.py                  # 调用 GPT_Sovits 服务
│   ├── progress.py             # 学习计划、统计、每日任务
│   └── api/                    # FastAPI 路由（Web 与 bot 共用）
├── web/                        # 前端
├── bot/                        # Telegram 适配层（长轮询/音频/保活，自 plana_chat 移植必要部分）
├── scripts/                    # 导入、索引、校验、启动脚本
├── data/                       # SQLite、用户进度、缓存、日志（运行时生成）
└── .venv/                      # 非 torch 的 Python 环境
```

---

## 4. 分阶段实施计划

### 阶段 0：地基（先跑通最小闭环）
- 初始化仓库结构、`config.yaml`、`.env`、`.venv`
- 设计 SQLite schema：`users`、`vocab`、`grammar`、`lesson`、`lesson_item`、`review_card`、`review_log`、`dict_entry`、`study_session`、`chat_history`、`daily_plan` 等
- 确认 Telegram 使用独立 bot token，创建新机器人

### 阶段 1：语音服务（GPT_Sovits）
1. 把 `tmp/model/*` **拷贝**入 `GPT_Sovits/models/`（`tmp` 原样保留，验证通过后再决定是否清理）；`plana_engine` 从 `plana_chat/voice/plana_engine` 拷入 `GPT_Sovits/engine/`；普拉娜权重（Plana-e15.ckpt、Plana_e16_s208.pth、ref.wav）从 `plana_chat/voice/models` 拷入 `GPT_Sovits/models/Plana/`（参考文本取自 plana_chat 配置，仅读取）
2. 改造 `tts_server.py`：
   - 支持**多角色切换**与按请求指定音色/情感
   - 兼容 **v2 与 v2ProPlus**：从权重 config 判断版本（`plana_engine` 的模型代码已含 v2Pro 分支，但 server 加载器只识别 v1/v2，需要补上 sv_emb / ge_to512 等路径）；阿罗娜、伊吹、普拉娜是 v2，可先行验证
   - 参考音频/参考文本按角色自动选取（从 `all.zip` + `all.txt` 中挑时长合适、发音清晰的句子；普拉娜使用其自带 ref.wav 与参考文本）
   - 客户端增加探活、自动拉起（借鉴 `plana_chat/plana_chat/tts/manager.py`）
3. 验证：5 个音色各合成一句并人工听感验收；记录单句耗时与显存
4. 额外能力：把常用课文/单词朗读**预生成 WAV 缓存**，减少实时合成压力

### 阶段 2：内容管道（资料 → 可学习数据）
1. **词典索引**：只导入核心 8–10 本（日汉双解、小学馆中日、新明解、大辞林、広辞苑、JMdict、MOJi、发音声调、类语/近义）到 SQLite/FTS5；其余保留文件不索引；提供「生词 → 释义/读音/声调/例句」查询
2. **教材结构化**（优先 N5/N4，N1-N3 后续补）：
   - 蓝宝书 N5/N4 文法（其次 N3、N2、N1）→ 语法点（接续、释义、例句、级别）
   - 红宝书/绿宝书 N5-N3 词汇（V2 的 N2/N1 后续补）→ 词表（假名、汉字、词性、释义、级别）；与词典声调/例句对齐
   - 标日初级上/下、综合日语第 1/2 册（其余册后续）→ 分课目录与课文/会话文本（扫描版走 OCR）
   - 五十音 → 清音/浊音/拗音表、笔顺资源、TTS 生成每个假名读音
   - 日常经典对话 → 场景会话语料
   - 视频课程仅登记目录/链接，不做转写（避免体积膨胀）
3. **AI 补充（`ai_data/raw`）**：五十音标准音频、NHK 简易新闻、Tatoeba/例句（标明来源与许可）、TTS 预生成听力材料
4. **质量校验**：抽取抽样核对、去重、发音/词性合法性检查；记录每份资料的来源与许可

### 阶段 3：学习引擎
- **SRS**：FSRS 算法，卡片类型（认读、听音辨义、拼写、例句填空）
- **学习路径**：默认「五十音 → N5 → N4 → …」；打卡、每日任务、复习队列、连续天数、正确率统计
- **能力模型**：词汇/语法/汉字分别记掌握度，驱动复习与推荐
- **听写与跟读**：TTS 朗读 → 用户输入/录音（录音先只做自评，不引入 ASR）
- **LLM 辅导**（`tutor/`）：语法讲解、错题解析、造句批改（带假名注音）、出题、N5-N1 场景对话（中日双语解释）

### 阶段 4：Web 网站
- 后端 FastAPI（REST/JSON + 会话认证；单用户本地部署可简化）
- 前端倾向**轻量方案**（FastAPI 模板 + HTMX/Alpine 或小型 SPA），移动端适配，深色模式，键盘操作
- 页面：学习计划/仪表盘、课程、单词卡（翻转 + 音频）、语法、测验、听写、词典、场景对话（文字 + 语音播放）、错题本、统计
- 音频全部走 GPT_Sovits 缓存

### 阶段 5：Telegram 机器人
- 仅移植 `plana_chat` 中必要的通用组件：长轮询适配器（`telegram.py` 骨架）、`audio.py`（WAV→OGG/Opus）、锁与进程管理；**不引入**其人格/好感度/精力等角色聊天逻辑
- 命令设计：
  - `/start` `/help`、`/plan`（今日任务）
  - `/review`（间隔复习，文字出题 + 语音朗读）
  - `/learn`（课程）、`/quiz`（小测）、`/dict 词`（查词）
  - `/chat`（日语会话练习，LLM + 角色语音回复）、`/voice 文本`（朗读）
  - `/stats`、`/set`（级别/目标/提醒时间）
- 推送：每日学习提醒（可配置时间）、复习到期提醒、连续打卡
- 语音消息回复（OGG/Opus），交互式按钮（Quiz 选项、卡片「会/不会」）
- 代理沿用本机 Clash（`127.0.0.1:7897`）

### 阶段 6：联调、部署与文档
- 端到端测试（Web + bot + TTS + LLM 降级）
- 启动脚本（`scripts/start_*.sh`），可选 `systemd --user` 常驻
- `README.md`：安装、配置、导入资料、常见问题
- 备份/导出学习进度

---

## 5. 关键技术决策

| 议题 | 决策 |
|---|---|
| 后端 | Python 3.12 `.venv` + FastAPI + SQLite（WAL）+ FTS5 |
| 语音运行 | conda `jp_learning` + `GPT_Sovits/tts_server.py`（Unix socket） |
| 推荐算法 | FSRS；不引入重型前端框架 |
| LLM | DeepSeek API（主）+ Ollama qwen2.5（备）；测试用单独 key |
| 词典 | 解析 MDX 入库（readmdict/mdict-utils），仅索引核心词典；4.1G 原始文件不动 |
| 模型兼容 | 先验证 v2 的「阿罗娜日配 / 伊吹」；再适配 v2ProPlus（爱丽丝/柚子/圣娅） |
| Telegram | 新建独立 bot，token 单独存放；绝不复用 plana_chat 的运行状态/数据库 |

---

## 6. 风险与对策

1. **v2ProPlus 推理适配**：`plana_engine` 模型代码支持 v2Pro，但 `plana_tts_server.py` 加载逻辑未处理 ProPlus 的 `sv_emb/ge_to512`。对策：参考本机 `~/my_software/GPT-SoVITS` 的推理代码补齐；若短期难通，先用 v2 模型（阿罗娜日配、伊吹）上线。
2. **参考音频质量决定音色**：从 `all.zip` 挑选 3–8 秒、干净、无特殊效果的句子，配合 `all.txt` 文本；逐角色做 A/B 试听。
3. **扫描版 PDF**：部分教材无文本层，需要 OCR（pymupdf + OCR 引擎），逐册确认；失败的书先跳过，不阻塞主线。
4. **MDX 解析兼容**：不同年代词典格式差异大，逐个试解析，只导入成功的；词典仅个人学习使用，不对外分发。
5. **Telegram 网络**：依赖本机代理；token 放 `.env` 并设 600 权限；白名单仅本人 user id。
6. **显存**：TTS 约 1G；本地 14B LLM 与 TTS 同跑会紧张，默认用云端 LLM，本地仅作降级和 bge-m3 语义检索。
7. **版权**：`user_data` 教材/词典只做个人学习与本地索引。

---

## 7. 已确认事项
1. 水平与目标：**零基础 → N5/N4**（课程从五十音起步，内容优先 N5/N4）
2. Telegram：**新建独立 bot**（需你提供 BotFather 新 token）
3. 音色：**阶段 1 先验证全部 6 个音色**（阿罗娜日配/中配、伊吹、爱丽丝、柚子、圣娅、普拉娜）试听后由你定默认；普拉娜模型从 plana_chat 拷贝
4. Web 前端：**轻量方案**（FastAPI 模板 + HTMX/Alpine）
5. `tmp/model` 模型先**复制**到 `GPT_Sovits`，验证无误后再决定是否清理 `tmp`
6. 红线：不改动 plana_chat 等其他项目文件，不修改 conda `plana` 环境

**需要你配合的前置项**：在 BotFather 新建学习专用 bot，把 token 给我/写入 `.env`（不经过聊天明文也可以，你自己写入 `jp_learning/.env` 后告知）。
