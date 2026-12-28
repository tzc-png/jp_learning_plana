# 日语学习项目

个人日语学习系统（零基础 → N5/N4）。包含本地 GPT-SoVITS 多角色语音服务、整理好的学习内容库，以及一个轻量 Web 学习页面。后续会继续加入学习计划/SRS、AI 辅导与 Telegram 机器人。

完整规划见 [PLAN.md](PLAN.md)。

## 当前进度

- [x] **阶段 1：语音服务** `GPT_Sovits/`（自包含，运行在本项目独立的 conda `jp_learning` 环境）
  - 6 个角色音色：`alona_jp`（阿罗娜日配）、`ibuki`（伊吹）、`alice`（爱丽丝）、`yuzu`（柚子）、`seiya`（圣娅）、`plana`（普拉娜）
  - 支持 v2 与 v2ProPlus（含 ERes2NetV2 说话人向量）、多角色热切换、句内切分、时长异常重试防截断
- [x] **阶段 2：实质内容** `data/jp.db`
  - 五十音 104 个（平/片假名、清音/浊音/半浊音/拗音）
  - JLPT 词汇 7808（N5 674 / N4 630 / N3 1658 / N2 1776 / N1 3070）：中文释义、音调、词性、例句（含假名标注）
  - JLPT 语法 526（N5 81 / N4 98 / N3 101 / N2 123 / N1 123）：N5/N4 已生成中文含义、接续、讲解、例句翻译
  - 汉字 2383（N5–N1）
  - 词典 30 万条：MOJi辞書、新時代日漢辭典、日汉双解词典（FTS 检索）
  - 日常口语句 62 条；文法笔记全文 1 份
- [x] **轻量 Web 页面** `web/`（FastAPI 后端 `jp_learning/api/app.py`）：
  - 二次元「小课堂」风格（普拉娜表情立绘拷贝自 plana_chat/assets，仅拷贝），学习模式首页 + 关卡：
    - **小剧场**（38 课，进入后分「自编剧场 / 书中剧场」两类）：
      - **自编剧场** 24 课（`hello` / `n4-te-shimau` 等，按 JLPT N5–N1 分类）
      - **书中剧场** 14 课（`book-ch01`~`book-ch14`，改编自《超好笑！我是日语学习书》，全为 N5）
      - 6 个角色均衡出场（阿罗娜/普拉娜/伊吹/爱丽丝/柚子/圣娅，台词各约占 16%），名字与日语名（アロナ・プラナ・イブキ・アリス・ユズ・セイア）与音色一一对应；默认语音角色为普拉娜 `plana`
      - 书中剧场基于对原书扫描版的 **OCR 实际内容**（`ai_data/processed/book_ocr/`，EasyOCR 日文模型）生成，改编自各章真实「实战会话」，脚本 `scripts/gen_book_lessons.py` + `scripts/ocr_book.py`
    - **单词卡**（N5–N1；「今日学习」= 到期复习 + 每日新词，「自由练习」= 随机浏览；翻转卡片、角色朗读、例句中文；学习模式卡片带「新卡 / 复习卡」标签，复习卡排在新卡之前）
    - **听写时间**（N5–N1；「今日练习」/「随机练习」同上；听角色发音写假名或罗马音）
    - **语法**（N5–N1；「语法卡」= SRS 今日学习 / 自由练习；「语法测验」= 今日/随机：助词填空 + 语法含义/接续题 + 真题文法题）
    - **单词**页同时含「**单词卡**」与「**单词测验**」（N5–N1；单词选择题：词义 / 词形 / 读音 4 选 1；「今日学习」= 今日单词队列（只含学过的词），「自由练习」= 该等级随机；与单词卡共用同一套单词与队列）
    - **对话学习**（和 6 个角色之一用日语/中文聊天；默认只用日语回复，问中文问题或要求解释时才加中文；可选 N5–N1 语法难度；聊天记录存服务端，可一键删除；角色回复可朗读）
    - **阶段**（N5 → N1 五个阶段：学满本阶段要求的单词+语法数后解锁晋级考核——综合卷 22 题：文字・語彙 10 + 文法 8 + 読解 4，正确率 80% 通过后进入下一阶段）
    - **资料库**（单词表 / 语法（含「文法精讲」图） / 课本 / 五十音 / 词典 / 口语）、**朗读测试**（含音频缓存统计与一键清理）
    - **设置**页：默认音色 / 默认等级 / 自动播放开关 / 自由练习每次随机 / 每日新词上限 / 每日新语法上限 / 每日单词测验题数 / 每日语法测验题数 / 每日听写题数 / 对话上下文 / 重置进度 / 清理音频缓存
    - 标签顺序：小课堂 - 小剧场 - 单词 - 语法 - 听写 - 对话 - 阶段 - 资料库 - 朗读 - 设置
  - **课本**（资料库 → 课本）：OCR 整理《新日本语教程》6 册（初1=N5、初2=N4、中1=N3、中2=N2、高1+高2=N1），按课查看基本句型、语法、生词、会话
  - 进度（XP、连续打卡、小剧场通关、错题本）存服务端 SQLite（`user_state` / `lesson_progress` / `mistake` 表），旧版浏览器 localStorage 会自动导入一次
  - 音频**有缓存**：`data/audio/tts/<音色>/<sha1(音色+文本)>.wav`，同一文本 + 音色只合成一次；短文本自动补句号提升稳定性
  - N5–N1 全部 7808 个词汇释义已清洗为纯中文短释义（并带中文词性），约 1.38 万条例句全部补中文翻译；N5–N1 语法 526 条全部有中文讲解
- [x] **阶段 3：学习引擎**（FSRS 间隔重复 + 每日计划 + 统计，服务端 SQLite 持久化）
  - 单词卡片用 **FSRS** 算法调度（`fsrs` 库），单词卡 / 测验 / 听写共用同一张卡片：答对记 Good，答错记 Again
  - 首页「今日日常」清单（7 项竖排：单词卡/单词复习/小测验/语法卡/语法复习/语法测验/听写；每项显示 x/y 进度，完成绿色 ✓、未完成红色 ✗，点击直达）
  - 每日新词上限（默认 10 个/等级，设置页可改 1–50，存 `meta` 表）+ 到期复习数；统计：连续打卡 / 累计复习 / 正确率 / 学习中单词
  - 进度存 `data/jp.db` 的 `card` / `review_log` / `daily_log` 表（换浏览器不丢）
  - **学习阶段**：N5–N1 五阶段，要求 = 对应《新日本语教程》分册全覆盖（初1/初2/中1/中2/高1+高2 共 100 课已 OCR 整理进 `textbook_lesson`；单词 + 语法双达标，数量取课本统计与该等级词库/语法库总量的较小值），达标后参加综合卷晋级考核（文字・語彙 10 + 文法 8 + 読解 4 题，80% 通过），记录在 `stage` 表
  - **入门测试**：入门班结课测试 50 题（40 选择 + 10 翻译，附详解）→ `entry_question` 表
  - **语法 SRS**：语法点也接入 FSRS（`card.item_type='grammar'`），每日新语法上限默认 5 个/等级；统计/首页同时显示学习中单词与语法
  - **对话学习**：6 个角色 × N5–N1 难度，调用 DeepSeek（复用 `.env` 的 key）；默认只回复日语，中文提问或要求解释时才附中文；学生日语句子有语法错误时用中文给出「纠正：」（不写日语更正值）；聊天记录存 `chat_message` 表，可删除
  - 设置页「重置进度」清空学习记录（含晋级考核，不含聊天记录）
- [ ] 阶段 5：Telegram 机器人（需新建 bot token）
- [ ] AI 辅导 / 意图识别（判断学习、改计划等）

## 快速开始

```bash
cd /home/tzc/jp_learning

# 一键启动（TTS 语音 + Web），需把 bin/ 加入 PATH
jp_learning on

# 其他命令
jp_learning off      # 停止全部
jp_learning status   # 查看状态
jp_learning restart  # 重启
```

> - `jp_learning` 命令来自 `bin/jp_learning`；首次使用先 `export PATH="$PWD/bin:$PATH"`（或写入 `~/.bashrc`，见下）。
> - Web 默认地址 http://127.0.0.1:8765 ；首次请求某个音色会加载模型（约 1~6 秒），结果自动缓存到 `data/audio/`；试听样本在 `data/tts_samples/`。
> - Python 依赖（Web 后端 + SRS）：`uv pip install --python .venv/bin/python fastapi "uvicorn[standard]" jinja2 pyyaml httpx python-dotenv readmdict python-lzo fsrs`（`fsrs` 用于间隔重复调度）。

## 服务管理（jp_learning 命令）

`bin/jp_learning` 管理两个常驻进程（TTS 语音 + Web），pid 与日志都在 `data/` 下。

| 命令 | 作用 |
|---|---|
| `jp_learning on` | 启动全部（Web 启动后会自动用默认浏览器打开） |
| `jp_learning off` | 停止全部 |
| `jp_learning status` | 查看状态 |
| `jp_learning restart` | 重启全部 |
| `jp_learning tts on\|off\|status` | 单独控制语音服务 |
| `jp_learning web on\|off\|status` | 单独控制 Web |

安装到 bashrc（新终端自动生效）：

```bash
echo 'export PATH="/home/tzc/jp_learning/bin:$PATH"' >> ~/.bashrc
```

## 访问密码与局域网访问

- Web 监听 `0.0.0.0:8765`，同一局域网/校园网下的其他设备（手机等）可通过 `http://<本机IP>:8765` 访问（本机 IP 可用 `hostname -I` 查看）。
- **本机（127.0.0.1）访问自动放行**，不要求密码；**其他设备**访问需输入访问密码。
- 密码存在 `.env` 的 `ACCESS_KEY=` 一行；**留空则不做访问控制**。
- 其他设备第一次访问会看到登录页，输入正确密码后记入 cookie（有效期 1 年），之后免输。
- 修改密码：编辑 `.env` 后 `jp_learning restart` 生效。

> 注意：当前是明文 HTTP（无 HTTPS），且无多用户/鉴权，密码只是简单访问门槛；请勿在不可信的公共网络下使用。

## 关于 IP 与端口（校园网 / 局域网）

- **IP 地址是每台设备独有的**：你的网站占的是自己电脑的 IP + 端口，别人搭网站用他们自己的 IP，互不冲突，端口号相同也没关系。
- **端口冲突只发生在同一台机器上**（两个服务不能同占一个端口）。
- 校园网下别人能否访问到你的地址，取决于网络是否做了「客户端隔离 / 防火墙」，与密码无关；密码只是让「能连到地址的人」进不去内容。

## 目录

```
jp_learning/
├── PLAN.md                 规划文档
├── README.md
├── config.yaml             配置（路径、TTS、LLM、Web 端口）
├── .env                    密钥（API key、访问密码，不提交）
├── .env.example            .env 模板
├── .gitignore
├── bin/jp_learning         服务管理命令（on/off/status/restart）
├── user_data/              原始资料（只读，未修改，不入 git）
├── ai_data/
│   ├── raw/                下载的开放数据集（OpenJLPT 等，不入 git）
│   ├── processed/          处理产物（book_chapters.json 等）
│   └── README.md           数据来源与许可（CC BY-SA 4.0 等）
├── GPT_Sovits/             语音推理服务（engine + models + tts_server.py + client.py；models 不入 git）
├── jp_learning/            核心 Python 包
│   ├── config.py db.py tts.py llm.py
│   ├── content/            五十音定义、MDX 解析
│   └── api/app.py          FastAPI 路由（含访问控制中间件）
├── web/                    轻量前端（原生 HTML/CSS/JS，无构建链；assets 头像不入 git）
├── scripts/                导入、翻译、验证、OCR、启动脚本
├── data/                   jp.db、audio 缓存、TTS 样本、日志（不入 git）
├── .venv/                  Python 3.12 环境（Web/脚本，不含 torch，不入 git）
└── (conda jp_learning)     独立 Python 3.10 环境（torch cu124、TTS 推理、EasyOCR）
```

## 语音服务说明

- 运行环境：conda `jp_learning` 环境（`/home/tzc/miniconda3/envs/jp_learning/bin/python`，本项目独立环境，训练/推理所需 torch 等依赖都在其中；不再依赖其他项目的 `plana` 环境）
- 引擎来源：从 `plana_chat/voice/plana_engine` 拷贝；v2ProPlus 所需 SV 模块与权重从本机 GPT-SoVITS 安装拷贝
- 模型：`GPT_Sovits/models/<voice>/`，每个音色含 `gpt.ckpt`、`sovits.pth`、`refs.json`（3 条参考音频与文本）、`character.json`
- Socket 协议（`data/tts.sock`）：
  - 请求：`{"text":"こんにちは","out":"/path/a.wav","voice":"plana","speed":1.0}`
  - 列出音色：`{"action":"voices"}`
- 客户端：`GPT_Sovits/client.py`（仅标准库）
- 参考音频可切换：`ref` 参数为 `refs.json` 中的序号；可在 `character.json` 的 `default_ref` 改默认
- 音色选择：Web 右上角可切换，或改 `config.yaml` 的 `tts.default_voice`

## 内容重建

```bash
.venv/bin/python scripts/import_dict.py          # 词典 -> dict_entry
.venv/bin/python scripts/import_kana.py          # 五十音
.venv/bin/python scripts/import_jlpt.py          # OpenJLPT 词汇/汉字/语法 + MOJi 中文释义
.venv/bin/python scripts/import_misc.py          # 口语 PDF + 文法笔记 docx
.venv/bin/python scripts/translate_content.py    # LLM 翻译语法/词义/精简释义（用测试 key）
.venv/bin/python scripts/fetch_jlpt_exams.py     # 下载 JLPT 各级真题/练习题（个人学习用，不入 git）
.venv/bin/python scripts/import_exam.py          # 真题题库 -> exam_question 表（晋级考核用）
.venv/bin/python scripts/import_entry_test.py    # 入门班结课测试 doc -> entry_question 表
.venv/bin/python scripts/import_grammar_notes.py # 文法精讲图片 -> web/assets/grammar_notes + data/grammar_notes.json
/home/tzc/miniconda3/envs/jp_learning/bin/python scripts/ocr_textbook.py --all --workers 2  # OCR《新日本语教程》6 册（GPU，ai_data/processed/textbook_ocr/，可断点续跑）
.venv/bin/python scripts/import_textbook.py --all                # OCR 文本 -> textbook_lesson（结构 + LLM 整理）
```

## 说明

- 所有写入仅发生在 `/home/tzc/jp_learning` 内；`plana_chat` 与 conda `plana` 环境保持只读（本项目现在使用独立 conda `jp_learning` 环境，不再依赖 `plana`）。
- 内容来源与许可见 [ai_data/README.md](ai_data/README.md)。词典、教材仅作个人学习使用。
- `tmp/` 仅作为临时文件交换区，不要存放重要文件。
