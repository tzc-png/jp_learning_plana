# ai_data 说明

本目录存放补充资料与加工产物。`raw/` 下为下载的原始数据集（保持原样），`processed/` 为清洗后的中间产物。

## 数据集来源与许可

### OpenJLPT（语法、词汇、汉字）
- 位置：`raw/OpenJLPT-main/`（下载自 https://github.com/evanclan/OpenJLPT）
- 许可：**CC BY-SA 4.0**
- 使用内容：JLPT N5–N1 词汇（7808）、汉字（2383）、语法（526），以及例句
- 归因（NOTICE.md 摘要）：OpenJLPT 汇编自以下来源——
  - Jonathan Waller's JLPT Resources (tanos.co.uk)，CC BY
  - JMdict / KANJIDIC2（EDRDG），CC BY-SA 4.0
  - Tatoeba 例句，CC BY 2.0 FR
  - OpenJLPT 贡献者原创语法内容，CC BY-SA 4.0
- 本项目对 N5/N4 语法与词汇补充的中文讲解/释义由 LLM 生成，作为 OpenJLPT 衍生数据同样按 CC BY-SA 4.0 使用；仅用于个人学习，不对外分发。

### open-anki-jlpt-decks（备用词表）
- 位置：`raw/open-anki-jlpt-decks-main/`
- 来源：https://github.com/jamsinclair/open-anki-jlpt-decks （MIT）
- 状态：已下载，暂未入库（OpenJLPT 已覆盖）。

### JLPT 真题题库（晋级考核）
- 位置：`raw/jlpt_exam/`（下载自 https://github.com/thuandaohong/jlpt-practice 的 `data/exams/`，使用脚本 `scripts/fetch_jlpt_exams.py`；跳过听力题）
- 入库：`exam_question` 表（`scripts/import_exam.py`），覆盖 N5–N1 的 文字・語彙 / 文法 / 読解 题目
- 版权：试题版权归 **JEES / 日本国际交流基金会** 所有，官方未授权公开再分发；**仅限个人本地学习使用**，不提交 git、不对外发布。如权利人要求会立即删除。

### 《新日本语教程》与文法精讲（user_data/hero3046）
- `user_data/hero3046/主教材《新日本语教程》+《超好笑我是日语学习书》/`：6 册扫描版（初1 N5 / 初2 N4 / 中1 N3 / 中2 N2 / 高1+高2 N1）→ 经 `scripts/ocr_textbook.py` OCR 到 `processed/textbook_ocr/`（不入 git），再用 `scripts/import_textbook.py` 结构化为 `textbook_lesson` 表；原文/音频仅个人学习，不对外分发。
- `user_data/hero3046/文法精讲/`：教学语法精讲图 → `scripts/import_grammar_notes.py` 按语法点匹配后复制到 `web/assets/grammar_notes/`（不入 git）。
- `入门班结课测试.doc` + 解答 → `entry_question` 表（`scripts/import_entry_test.py`）。

### 本地资料（user_data，只读未修改）
- `user_data/data/词典/`：MOJi辞書、新時代日漢辭典、日汉双解词典 → 已索引到 `data/jp.db` 的 `dict_entry`（仅个人本地查询，不分发）。
- `user_data/data/日语日常经典对话（推荐）.pdf` → 62 条口语句 → `phrase` 表。
- `user_data/data/名、动、形、助词文法.docx` → 文法笔记全文 → `doc_note` 表。
- `user_data/data/五十音字帖/`、`标日6册pdf/`、`综合日语电子书/`、`红蓝绿宝书/` 等：多数为扫描版 PDF（无文本层），暂未入库；JLPT 词表/语法已由 OpenJLPT 覆盖。

## 重新生成索引

```bash
.venv/bin/python scripts/import_dict.py
.venv/bin/python scripts/import_kana.py
.venv/bin/python scripts/import_jlpt.py
.venv/bin/python scripts/import_misc.py
.venv/bin/python scripts/translate_content.py
```
