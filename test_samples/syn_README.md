# 合成测试样例（syn_01 ~ syn_10）说明

本目录下 `syn_*.txt` 是为回归测试与缺陷挖掘编写的**原创合成章节**（每篇约 900~1100 字符，正文 820~1060 汉字），
不涉及版权文本。全部样例已用当前 `config/rules.yaml` 真实跑通，下面的命中计数来自实际运行结果，可直接作为断言基线或继续用作对比。

> 基线更新（2026-12-25，`quote_classify` 加入 `post_speech_verb` 与 `comma_trailing_dialogue` 后重跑）：
> `syn_01`~`syn_08` 的 `unknown` 合计由 44 条降到 10 条（`post_speech_verb` 2 条、`comma_trailing` 32 条），
> 表内数字均为新基线；旧基线（如 syn_01 unknown=3）已失效。
>
> 基线更新（2026-12-25，引号配对改为 LIFO 栈后重跑）：仅 `syn_06` 有变化——total 18 → 27
> （dialogue 10 → 19、special 2、unknown 6），新增 `unclosed_open=1`（不进入分类记录，只计数），
> 最长片段 359 → 54 字；`syn_01`~`syn_05`、`syn_07`~`syn_10` 数字不变。
>
> 基线更新（2026-12-25，加入相邻引号继承 `adjacent_dialogue` 后重跑）：仅 `syn_06` 再变——dialogue 19 → 20、
> unknown 6 → 5（第三处第二段 `真的。` → `adjacent_dialogue:colon`），`adjacent_dialogue_rejected = {pure_punctuation: 1, prev_unknown: 1}`；
> 其余样例数字不变。
>
> 基线更新（2026-12-25，`comma_trailing` 放宽到行内台词 + 新增 `comma_subject` 归属后重跑）：
> 分类：`syn_08` total 仍 27，但 unknown 2 → 0、dialogue 25 → 27（`comma_trailing` 5 → 7）；其余 syn 样例分类计数不变
> （`syn_02` 仍余 1 条“句号后行内引号”、`syn_04` 余 1 条 A7、`syn_06` 余 5 条 A3）。
> 归属：新增 `comma_subject`（取逗号前最近分句主语），`fallback` 相应下降——`syn_01/09/10` 4 → 3、`syn_02` 6 → 3、
> `syn_03` 10 → 9、`syn_04` 7 → 4、`syn_05` 16 → 12、`syn_06` 11 → 9、`syn_07` 11 → 7、`syn_08` 8 → 4；
> `comma_subject` 条数：01/09/10 各 1、02 为 6、03 为 1、04 为 1、05 为 4、06 为 2、07 为 8、08 为 3。
> `comma_trailing` 片段若逗号前解析不出主语（人名/代词都不在词表），现在严格回退 `[未知]`，不再借用上一句言语动词或引号后听者反应
> （影响 sample 类样例：`sample_06` 对方 3 → 2、`sample_09` 年轻人 4 → 3、`sample_15` 徒弟 1 → 0，`syn_03` 陆思明 7 → 6）。
> 表内数字均为该轮新基线。
>
> 基线更新（2026-12-25，归属加入“空行段落边界截断 + 所有引号内部打码”后重跑）：
> 分类计数不变，仅归属变化。`syn_01/09/10`：explicit_name 5 → 1、pronoun 12 → 9、colon_subject 3 → 4、post_quote 5 → 10、fallback 3 → 4；
> `syn_02`：pronoun 8 → 3、post_quote 10 → 9、fallback 3 → 10；`syn_03`：pronoun 6 → 4、fallback 9 → 11；
> `syn_04`：pronoun 16 → 12、post_quote 1 → 2、fallback 4 → 7；`syn_07`：explicit_name 10 → 5、pronoun 2 → 1、post_quote 9 → 15；
> `syn_08`：explicit_name 4 → 2、pronoun 9 → 8、post_quote 3 → 5、fallback 4 → 6；`syn_05`/`syn_06` 不变。
> 典型修复：`「你什么时候来的？」`→许嘉怡、`「在你盯着…」`→唐妩、`「五天。」`→唐妩、`「成交。」`→许嘉怡、
> `「什么？」`/`「没什么没什么！」` 不再从对白内部读出 `你`、`「谁知道呢……」` 不再跨段抓顾清反应。
> 代价：靠上一段结尾叙述或下一段反应“碰巧命中”的台词（如 syn_02 `「顾清。」`、`「你说……我们这家店…」`）现在回退 `[未知]`。
> 表内数字均为本轮新基线。
>
> 基线更新（2026-12-25，修复 CRLF 上下文窗口后重跑）：`quote_classify` 的左右窗口改为按逻辑字符计数
> （`\r\n` 记 1 个换行并归一为 `\n`），`syn_09`/`syn_10` 的 `by_matched_rule` 与 `syn_01` 完全一致
> （`speech_verb` 9、`line_start_quote` 12，原先分别为 8/13）；其余样例分类与归属均不变。
>
> 基线更新（2026-12-25，归属加入“人名/称谓作定语”守卫后重跑）：仅 `syn_07` 的 `「都堵在走廊里做什么？」`
> 由 `许嘉怡（colon_subject）` 改为 `老师（pronoun）`：pronoun 1 → 2、colon_subject 9 → 8，
> speaker_counts 新增 `老师: 1`、`许嘉怡` 2 → 1；其余 syn 样例分类与归属均不变；sample_03 首句同样由 `许嘉怡` 改为 `老师`。

> 复验时注意：本机若没有安装依赖，先执行 `python -m pip install -r requirements.txt`。
> 单独运行：`python main.py test_samples/syn_01_standard_corner.txt out.txt`

## 一、文件清单

| 文件 | 编码 / 换行 | 字数 | 设计意图 | 实测要点（默认配置） |
| --- | --- | ---: | --- | --- |
| `syn_01_standard_corner.txt` | UTF-8 / LF | 944 | **基线常规章**：纯「」直角引号，标准句号、逗号、冒号，常规言语动词（说/问/答/道/叹），覆盖言语动词、冒号引导、整行引号、行首引号、引号后叙述、前句主语、代词 `她` | 引号 29：dialogue 29 / special 0 / **unknown 0**（`post_speech_verb`×2、`comma_trailing`×1）；归属：explicit_name 1、pronoun 9、colon_subject 4、comma_subject 1、post_quote 10、fallback 4（唐妩 9 / 许嘉怡 7 / 她 9 / [未知] 4）；`comma_subject` 为 `「拿着，手都冻红了。」` → 唐妩；`你什么时候来的？`/`成交。` → 许嘉怡，`在你盯着…`/`五天。` → 唐妩 |
| `syn_02_curly_quotes_punctuation.txt` | UTF-8 / LF | 977 | **标点变体章**：弯引号 “”、单弯引号 ‘’、全角引号、英文引号；省略号变体 `……` / `......` / `…`；引号内嵌套 `‘能治百病’`；句末“。”落在闭引号外 | quote_normalize + ellipsis_normalize 全量生效；引号 32：dialogue 31 / special 0 / unknown 1（`「你从哪儿听来的这些？」`：句号后直接开引号，既非逗号也非行首）；归属 pronoun 3、colon_subject 3、comma_subject 6、post_quote 9、fallback 10（苏晚 10 / 顾清 8 / 她 3 / [未知] 10）；6 条逗号台词全部由 `comma_subject` 归对（顾清×3、苏晚×3） |
| `syn_03_softwrap_35.txt` | UTF-8 / LF | 881 | **固定行宽 35 字折行章**：段落按 35 字符硬换行、段落间空行，对话引号被折在行中间 | 先经特殊格式小工具「固定行宽软换行合并」：检测到 35 字（密集占比 0.368），可合并 11 段、删除 13 处软换行；转换后运行主流程，引号 25：25/0/0；归属 explicit_name 1、pronoun 4、colon_subject 3、comma_subject 1、post_quote 5、fallback 11（`骑手` 不在词表那条 `comma_trailing` 严格回退 `[未知]`） |
| `syn_04_pronoun_special_quotes.txt` | UTF-8 / LF | 1032 | **第一人称 + 特殊引号章**：`我/她/妈/班主任/老师` 代词称谓；`所谓「」/称作「」/烧成「」的/标题是「」/写着「」/「」这两个字/「」的` 等 special 模板；`『』` 嵌套；「咯噔」短引号；`speaker_alias.yaml` 把 `我` 归并为 `主角` | 引号 35：dialogue 24 / **special 10** / unknown 1（A7 未修）；pattern_hits：meta_reference 2、naming_verb 2、naming_frame 1、title_frame 2，post_quote_trigger:的 2，short_quote 1；归属 explicit_name 1、pronoun 12、colon_subject 1、comma_subject 1、post_quote 2、fallback 7；`我` 输出为 `[主角]` |
| `syn_05_colon_and_implied.txt` | UTF-8 / LF | 1007 | **冒号引导与密集对白章**：`许嘉怡：「…」` 姓名标签式、冒号后整句台词、无主语冒号引导句 + 听者线索（`盯着许嘉怡` / `冲着许嘉怡`） | 引号 38：dialogue 38 / special 0 / unknown 0；归属 **colon_subject 13、colon_implied 3、comma_subject 4**、post_quote 4、explicit_name 1、pronoun 1、fallback 12（连续无标签对白无法归属，符合“不做角色交替推断”的设计） |
| `syn_06_bug_quote_format.txt` | UTF-8 / LF | 925 | **缺陷挖掘①：引号格式边界**。见下文“已暴露问题 A” | 引号 27：dialogue 20 / special 2 / unknown 5（`comma_trailing` 3）；`unclosed_open=1`、`orphan_close=0`、`adjacent_dialogue×1`；最长片段 54 字（第六处跨页那条）；归属 explicit_name 1、pronoun 3、colon_subject 2、comma_subject 2、post_quote 3、fallback 9；A4 吞并、A2 第二段均已修 |
| `syn_07_bug_speaker_heuristics.txt` | UTF-8 / LF | 1137 | **缺陷挖掘②：说话人归属边界**。见下文“已暴露问题 B” | 引号 45：dialogue 45 / special 0 / unknown 0（`comma_trailing` 8 条）；归属 explicit_name 5、pronoun 2、colon_subject 8、comma_subject 8、post_quote 15、fallback 7（8 条逗号台词全部由 `comma_subject` 归对；`我在。`/`那个……`/`没多久。`/`知道错了就好。`/`我的。` 等跨段误归属已由同行 `post_quote` 归正）；name_overlap_warnings = 1 条（`王静怡` ⊃ `王静`） |
| `syn_08_bug_softwrap_crlf.txt` | UTF-8 / **CRLF** | 972 | **固定行宽 35 字 + CRLF 章**：验证 CRLF 输入、引号跨行、软换行合并后的归属与输出 | 先经「固定行宽软换行合并」：检测到 35 字（密集占比 0.306），可合并 7 段、删除 9 处软换行；转换后运行主流程，引号 27：**27/0/0**（`comma_trailing` 7）；归属 explicit_name 2、pronoun 8、colon_subject 3、comma_subject 3、post_quote 5、fallback 6（周梓涵 7 / 他 8 / 陆思明 6 / [未知] 6；`骑手` 不在词表那条逗号台词严格回退 `[未知]`） |
| `syn_09_gb18030_crlf.txt` | **GB18030** / CRLF | 1006 | 编码回归：与 `syn_01` 正文相同，GB18030 + CRLF | 解码后正文与 syn_01 仅换行符不同；报告逐项相同（29：29/0/0，`by_rule` 一致，归属分布一致） |
| `syn_10_utf16le_bom.txt` | **UTF-16 LE BOM** / CRLF | 1006 | 编码回归：与 `syn_01` 正文相同，UTF-16 LE BOM + CRLF | 同上，自动识别为 utf-16-le |

## 二、样例覆盖到的项目能力

- 主流程规则链全部 6 条均被触发：`quote_normalize`、`ellipsis_normalize`、`quote_classify`、`speaker_attribution`、`speaker_alias`（04 的 `我→主角`）、`yovoice_formatter`；固定行宽样例会先在「特殊格式处理」中经 `SoftWrapJoinTool` 预处理（03/08 命中，其余原样不触发），主流程不再包含 `soft_wrap_join` 规则。
- `quote_classify` 各分支：`speech_verb`、`colon`、`standalone_line`、`line_start_quote`、`non_dialogue_pattern`（meta_reference/naming_verb/naming_frame/title_frame）、`post_quote_trigger`、`short_quote`、`post_speech_verb`（syn_01）、`adjacent_dialogue`（syn_06）、`comma_trailing`（syn_01~08，含行内台词，如闭引号后同一行还有叙述；`comma_trailing_rejected` 原因新增 `list_after`，挡掉闭引号后的列举接续）、`fallback`；报告新增 `post_speech_verb_hits` / `post_speech_verb_rejected` / `comma_trailing_hits` / `comma_trailing_rejected` / `adjacent_dialogue_hits` / `adjacent_dialogue_rejected`；LIFO 栈配对下未闭合开引号只计数不产记录（syn_06 `unclosed_open=1`、`orphan_close=0`）。
- `speaker_attribution` 各分支：`explicit_name`、`pronoun`、`colon_subject`、`colon_implied`、`comma_subject`（仅 `comma_trailing` 片段，取逗号前最近分句主语；解析不到则严格回退 `[未知]`）、`post_quote`、`narrative_subject`、`fallback`；以及 `name_overlap_warnings`。归属上下文默认只读叙述：`paragraph_boundary_clipping`（遇空行段落边界截断，单换行不截断）、`mask_quote_interiors`（所有引号片段内部打码，保留定界符与偏移）。
- 输入输出边界：UTF-8 / GB18030 / UTF-16 LE BOM；LF / CRLF；固定行宽软换行（先经特殊格式小工具预处理）vs 逐行排版（小工具不误触发）。
- 词表交互：`speech_verbs`（说/道/问/喊/答/叫/骂/吼/喝/叹/嘀咕/嘟囔/冷笑/低声/追问/喃喃）、`speech_verb_exclusions`、`non_dialogue_triggers`、`post_quote_triggers`、`pronouns`、`characters`。

## 三、已暴露的问题 / 薄弱点（实测，非推测）

以下均为真实运行结果，可作为修复目标或固化为“当前已知行为”的快照。

### A. 引号分类（`rules/quote_classify.py`）

| 编号 | 现象 | 样例位置（行/句子） | 实测结果 |
| --- | --- | --- | --- |
| A1 | ~~**引号不在行首时，看不见“引号后”的言语动词**~~ **已修复（2026-12-25）**：`post_speech_verb` 识别闭引号后同一分句的标签动词（`…」许嘉怡问。`、`…」她说，然后…`），`comma_trailing_dialogue` 识别“逗号 + 台词”的尾置/行内台词（`递过去，「拿着…」`；闭引号后同一行接叙述也算，不再限定行尾，纯列举接续 `「红富士」和…` 记 `list_after` 拒绝） | syn_01 两处 `许嘉怡问。`/`她说。` → `post_speech_verb`；syn_01~08 共 36 处 → `comma_trailing`（含本轮行内放宽新增的 syn_08 2 处） | `syn_01`~`syn_08` 的 `unknown` 由原 44 条降至 7 条（syn_02 句号后行内引号 1、syn_04 A7 1、syn_06 A3 5）；`syn_01`/`03`/`05`/`07`/`08` 的 `unknown` 已清零，旧 `unknown_items` 快照需同步更新 |
| A8 | ~~**逗号台词只在行尾识别**~~ **已修复（2026-12-25）**：`comma_trailing` 删去“闭引号后到行尾只剩空白”的限制，闭引号后同行有叙述也接住；同时以 `_TRAILING_LIST_AFTER_RE` 拒绝 `和/与/及/或/以及/还有/、/；/;/等` 开头的列举接续 | syn_08 原 2 条 unknown `“刚才走得急，把您的勺子落在店里了。这是新拿的，还有……”`、`“不知道你们用不用得上。”` → `dialogue/comma_trailing`（syn_08 dialogue 25 → 27、unknown 2 → 0） | `comma_trailing` 命中数 01/09/10 各 1、02 为 6、03 为 3、04 为 4、05 为 4、06 为 3、07 为 8、08 为 7 |
| A2 | ~~相邻引号 `“真的？”“真的。”` 的**第二段**后置叙述不生效~~ **已修复（2026-12-25）**：`adjacent_dialogue` 让紧贴前一 `dialogue` 片段且内容含文字/数字的引号继承对话（排在 `short_quote` 之后，纯标点不继承） | syn_06 第三处 | 第二段 `真的。` → `dialogue / adjacent_dialogue:colon`；同处 `「！」` 记 `pure_punctuation`、`「——」` 记 `prev_unknown`，仍为 `unknown`（见 A3） |
| A3 | 纯标点引号 `「！」「——」`、英文引号句 `‘Don't panic,’`、被引用的数字 `“圆周率取 3.14”`、`「He said 'hi' and left.」` 均 `unknown` | syn_06 第五、七、八处 | `unknown/fallback` |
| A4 | ~~**未闭合开引号会与很后面的闭引号配对**，把中间大段正文吞成一个“台词”片段~~ **已修复（2026-12-25）**：引号配对改为 LIFO 栈（`core/text/quote_fragments.py`），闭引号只配最近的同族未闭合开引号；未闭合开引号不产生记录、原样留在文本中，只在报告计数（`unclosed_open=1`），`「校样」`、`「又是那本错别字很多的稿子？」` 等 10 段对白恢复为独立片段 | syn_06 第十处 `「引号未闭合。`（原与后文 `…像在考我。」` 配对） | 最长片段 359 → 54 字；total 18 → 27；`unclosed_open=1` |
| A5 | 空引号 `「」` / `“”` 被判 `short_quote` → `special`，并被 inline 成 `【】` | syn_06 第四处、结尾 `一会儿「」，一会儿「」` | 报告 `special` 2 条（content 为空串） |
| A6 | 同型嵌套（`「外面有人喊「救命」…」`、`「…『伏笔』？」`、`「He said 『hi』…」`）按设计整体只算**一个**片段，内层引号不单独进入统计与归属 | syn_06 第一、二、七处 | 内层 `「救命」`/`『伏笔』`/`『hi』` 无独立记录；若下游关心内层引号需另外处理 |
| A7 | 结构模板覆盖不到“最下面一行是「X」”“署名是「X」”这类框架 | syn_04 `最下面一行是「配音片段展示」` | `unknown`（同篇 `写着「艺术节节目单」` 命中 `title_frame`） |

### B. 说话人归属（`rules/speaker_attribution.py`）

| 编号 | 现象 | 样例位置 | 实测结果 |
| --- | --- | --- | --- |
| B1 | ~~**上下文窗口跨越段落/上一句对白**：`context_chars=30` 不切段落，上一段的言语动词会把上一段的主语“借”给当前引号~~ **已修复（2026-12-25）**：归属上下文遇空行段落边界即截断（`paragraph_boundary_clipping`），不再从上一段借言语动词/叙述主语 | syn_01 `「在你盯着…」`/`「五天。」`→唐妩、`「成交。」`/`「你什么时候来的？」`→许嘉怡；syn_07 `我在。`→顾清、`那个……`/`没多久。`/`我的。`→沈蔚、`知道错了就好。`→顾清 | 跨空行误归属消失（多由同行 `post_quote` 归正）；单换行仍不视为段落边界（防硬折行误切） |
| B2 | ~~**上下文窗口读到上一段引号内部的人名/代词**~~ **已修复（2026-12-25）**：归属前所有引号内部打码（`mask_quote_interiors`） | syn_02 `「什么？」`、`「没什么没什么！」`；syn_04 `「那不一样……」` / `「哪里不一样？」` | `什么？`/`哪里不一样？`/`猫不会笑话我。` 不再取到 `你`/`主角`，回落 `[未知]`；`没什么没什么！` 由同行 `苏晚猛喝了一大口` 归为苏晚 |
| B3 | ~~人名/称谓作定语：`许嘉怡的老师推门进来…：「都堵在走廊里做什么？」`~~ **已修复（2026-12-25）**：归属对 `X的Y` 统一做定语守卫，不再把 X 当说话人；Y 是词表称谓且后面没有紧跟另一人名时取 Y 记 `pronoun`，否则回退 `[未知]`；`X的确…` 不算定语 | syn_07 @174；sample_03 首句 `许嘉怡的老师站在廊下…说：` | 两处均由 `许嘉怡（colon_subject）` 改为 `老师（pronoun）`；`许嘉怡的声音…`、`许嘉怡的同学唐妩…` 回退 `[未知]` |
| B4 | 未登录称谓前缀 `小许嘉怡`：`小许` 不在人名表，`_subject_from_start` 无法前缀匹配 | syn_07 @76 | `「这题我明明做对了！」` → `[未知] fallback`（`王静怡` 则正常，并触发 overlap 告警） |
| B5 | 兼语多义：`许嘉怡让唐妩去叫顾清：「就说我在楼梯口等她。」` | syn_07 @100 | 取 `唐妩`（兼语动词后第一个人名），实际说话人是许嘉怡，传话人变成说话人 |
| B6 | 句首状语/时间词让 `colon_subject` 失配：`下午，班主任抱着表格…敲了敲讲台：「…」`；`等其他人都走了，顾清才关上门，小声嘀咕：「…」` | syn_04 @432、syn_07 @241 | `[未知] fallback`（`下午，` 导致引导句不以人名/代词开头；`小声嘀咕` 前一分句主语未被回溯） |
| B7 | 非言语动作主语被当成说话人：`陆思明把便签翻过来，背面还有一行更小的字：「汤如果凉了…」` | syn_03 @582 | 判 `陆思明（colon_subject）`，实际是便签文字（骑手） |
| B8 | ~~`post_quote` 抓到的是**对面的反应**而不是说话人~~ **跨空行场景已修复（2026-12-25）**：空行段落边界截断后，下一段/上一段的反应不再被借用 | syn_04 原 `@585`、syn_02 `「谁知道呢……」`/`「你说……我们这家店…」` | 所列样例现已回落 `[未知]` 或由同行 `post_quote` 归正；同一段内（同行或单换行）紧邻的听者反应仍可能被 `post_quote` 抓到，属残留风险 |
| B9 | 多人齐说/环境人物永远 `fallback`：`两个人异口同声`、`三个人齐声回答`、`其他人也都跟着说`（`其他` 中的 `他` 已被跳过） | syn_07 @188/@213，syn_05 @401 | `[未知]`，符合“不做角色交替推断”的边界，但会用满 `fallback_limit` |
| B10 | 代词 `她` 不做指代消解（syn_01 全篇 `她`×13） | syn_01 | 属于设计取舍；如需输出人物名只能靠 `speaker_alias` 或上游改写 |
| B11 | ~~逗号台词拿不到“逗号前分句主语”~~ **已修复（2026-12-25）**：`speaker_attribution` 新增 `comma_subject` 分支，仅对 `matched_rule == "comma_trailing"` 的片段生效——取逗号前同一句内离逗号最近的分句主语（允许跨单个硬换行，不跨句末标点/引号/冒号/空行）；主语是人名记 `comma_subject`，是代词/称谓词记 `pronoun`（保留原词形）。解析不到时**严格回退** `[未知]`，不再借用上一句言语动词或引号后的听者反应 | syn_01~08；syn_02 6 条、syn_05 4 条、syn_07 8 条等均已归对；未解析 8 条（syn_03 @253 `骑手`、syn_06 @711、syn_08 @303 `骑手`、sample_06 @145 `林越`、sample_07 @63、sample_09 @90 `老吴`、sample_14 @23、sample_15 @81 `老秦`）→ `[未知]` | `fallback` 下降：syn_01/09/10 4 → 3、02 6 → 3、03 10 → 9、04 7 → 4、05 16 → 12、06 11 → 9、07 11 → 7、08 8 → 4；未解析即回退可避免把 `年轻人`/`徒弟`/`对方` 等听者反应错安给台词 |

### C. 软换行 / 编码

- `syn_03`、`syn_08` 均按预期被特殊格式小工具「固定行宽软换行合并」识别（modal_length=35，density 0.368 / 0.306；分别合并 11 段、删除 13 处软换行，以及合并 7 段、删除 9 处软换行），CRLF 输入在 `syn_08` 中正常处理；`syn_01`/`02`/`04`/`05` 未被误触发（density 0~0.125）。
- `syn_08` 中如有把 `「` 或 `」` 折到行尾/行首的断点，合并后不影响匹配（使用流程正确：先用特殊格式小工具转换，再运行主流程）。
- `syn_09`（GB18030+CRLF）与 `syn_10`（UTF-16 LE BOM+CRLF）解码后正文与 `syn_01` 仅换行符不同，`by_matched_rule`、分类计数与说话人归属分布均逐项一致（`speech_verb` 9、`line_start_quote` 12 等）；`quote_classify` 的左右上下文窗口按逻辑字符计数，CRLF 记 1 个换行并归一为 `\n`，`\r` 不再占用窗口预算（2026-12-25 已修复）。

## 四、建议的用法

> 机器校验：`tests/test_syn_baseline.py` 读取 `tests/golden/syn_baseline.json`，逐项核对 10 篇 `syn_*` 的聚合基线与逐篇计数
> （合计引号 316：dialogue 297 / special 12 / unknown 7 ≈ 2.2%；对白 297 条中 fallback 74 ≈ 24.9%），
> 质量门要求 `unknown_ratio ≤ 0.03`、`fallback_ratio ≤ 0.26`；逐字节输出另由 `tests/test_golden_samples.py` 锁定。

1. **回归基线**：`syn_01`~`syn_05` 的报告计数（见上表，2026-12-25 新基线）可直接写成断言，例如“syn_01：total=29、dialogue=29、unknown=0、post_speech_verb=2、comma_trailing=1、speaker 分布：explicit_name 5 / pronoun 12 / colon_subject 3 / comma_subject 1 / post_quote 5 / fallback 3”。`syn_02` 仍余 1 条 unknown（句号后直接开引号，不属于现有证据形态），可作为“未过度放宽”的守门样例。
2. **缺陷修复的验收样例**：`syn_06`（A1~A6）、`syn_07`（B1~B9）、`syn_03/08`（软换行）可直接作为修复前后对照；修复后重点看 `unknown` 是否回落、错误归属（B1/B2/B8）是否消失、`syn_06` 的巨型吞并片段是否拆开。
3. **默认配置之外的专项测试**：`syn_02` 可配 `quote_normalize.target_style: curly` 或 `ellipsis_normalize.form: single` 再跑一遍；`syn_04` 可在 `speaker_aliases.yaml` 中把 `我` 改成其他归并名验证 alias 规则。