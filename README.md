# novel_tool

把小说 txt 整理成适合语音合成（如 Yovoice）使用的文本工具。

它会自动统一引号、省略号，分清哪些引号是人物对话、哪些只是特殊用法，尽量判断每句对话是谁说的，最后按「旁白：内容 / 角色：台词」输出。固定行宽折行这类少见排版，可以先用「特殊格式处理」页的小工具转换。既可以用桌面窗口点着用，也可以用命令行批量处理。

## 普通用户：下载即用（Windows，不需要装 Python）

1. 打开 [Releases](https://github.com/Zi-xxx/novel_tool/releases/latest) 页面，下载最新的压缩包（例如 `novel_tool_v0.3.0_windows_x64.zip`）。
2. 把压缩包整个解压到一个文件夹，不要只拖出 exe：要让 `novel_tool.exe` 和 `config` 文件夹放在一起。
3. 双击 `novel_tool.exe` 打开桌面窗口。
4. 切到「一键处理」页，选择小说 txt，确认输出格式为「YoVoice 故事模式」，点击运行；看完报告后点「保存输出…」导出结果。一键处理使用内置规则预设，不受 `rules.yaml` 里 `pipeline` 改动的影响，但仍会读取配置参数和词表。
5. 如果整篇小说用了少见的特殊排版（例如每句台词都写成行首冒号 `: 台词`，或按固定行宽折行），先去「特殊格式处理」页选对应小工具，预览后另存一份标准格式文件，再回「一键处理」运行。
6. 想处理得更准，可以再用「词表编辑」「人名候选」「引号候选」「说话人归并」做微调；如果一键结果仍不理想，可以打开「高级模式」，先做格式体检，再按推荐和冲突提示调整本次规则方案后运行。

压缩包里的 `README.txt` 也有一份同样简单的上手说明。

## 界面里每个页签是做什么的

在任意页签选择小说后，其它页签会共用这份文件路径。

| 页签 | 通俗解释 |
| --- | --- |
| 词表编辑 | 修改程序用到的各类词表，比如“说、道、问”这些说话动词、人物名单等 |
| 人名候选 | 扫描小说里可能是人名的词，看看例句，勾选后加入人物名单 |
| 引号候选 | 列出小说里的引号片段，把其实不是对话的挑出来，加入“不是对话”词表 |
| 说话人归并 | 同一个人有不同的叫法时，把它们合并成同一个名字，并可自定义输出名 |
| 特殊格式处理 | 手动选择一种小工具（「行首冒号台词转引号」或「固定行宽软换行合并」），预览命中后另存标准格式文件，再交给主流程处理 |
| 一键处理 | 选小说 txt，输出格式固定为「YoVoice 故事模式」；使用内置规则预设运行整套流程，查看分类、说话人、输出统计，并保存结果 |
| 高级模式 | 替代原「规则开关」：先体检小说格式特点，查看每条规则的一句话简介，点击“采用”推荐项，查看静态冲突和保守的文本级冲突提示；右侧还列出默认关闭的「说话人归属细化策略」，显示风险等级、本小说试算可补句数和示例，点击“采用策略”才会启用；按当前草稿运行，草稿不写回 `rules.yaml`，也不影响一键处理 |

## 主要特性

- **处理流程由配置决定**：每一步做什么、按什么顺序做，都写在 `config/rules.yaml` 里；要加新步骤，只需在 `rules/` 写一个 `Rule` 子类并登记到 `pipeline`，不用改主程序。
- **词表可以随时改**：说话动词、误判排除词、触发词、非对话引号词、人物名表、代词与称谓词表都在 `config/wordlists/` 里，记事本或界面「词表编辑」都能改。
- **运行结果看得见**：每步处理都会写统计报告；界面「一键处理」会展示引号分类计数、命中原因、未分类示例、说话人分布和输出统计，跑完可点「保存输出…」另存文件。
- **一键处理与高级模式分开**：「一键处理」始终用内置规则预设、唯一的「YoVoice 故事模式」和保守归属策略（四条细化策略强制关闭），不会被之前的草稿影响；「高级模式」提供小说格式体检、规则简介、推荐项点击采用、静态硬冲突拦截、保守的文本级冲突提示，以及默认关闭的说话人归属细化策略（可看单独开启的试算句数和示例，点击采用才生效）。每条规则都可查看说明、配置段、引用词表和源码位置；高级模式草稿只在本次会话有效，不写回 YAML。
- **编码省心、写文件安全**：输入自动识别 UTF-8、UTF-8 BOM、GB18030、UTF-16、UTF-32；输出保持原换行风格，并通过临时文件原子替换写出，不会写一半损坏原文件。
- **特殊格式单独处理**：主流程只处理标准格式，不加载特殊格式检测；少见的排版格式由「特殊格式处理」页的手动小工具单独转换。当前内置「行首冒号台词转引号」（`: 台词` / `：台词` → `「台词」`）和「固定行宽软换行合并」（把固定字数折行的段内换行合并成一行），每个小工具单一职责、可独立扩展。

## 从源码运行

需要 Python 3.10 或更高版本（开发和打包用的是 Python 3.14），桌面窗口还需要标准库 `tkinter`。运行时依赖只有 PyYAML。建议在项目根目录建虚拟环境后安装依赖（Windows PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

cmd 使用 `.venv\Scripts\activate.bat`，macOS/Linux 使用 `source .venv/bin/activate`；`.venv/`（以及 `venv/`）已在 `.gitignore` 中忽略。
不激活虚拟环境时，也可以直接用 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`、`.\.venv\Scripts\python.exe main.py ...`；
打包时先激活虚拟环境，或设置 `$env:PYTHON = ".venv\Scripts\python.exe"` 再运行 `build.bat`。

开发、打包与质量门（含 PyInstaller、ruff、测试）：

```bash
python -m pip install -r requirements-dev.txt
```

## 使用方式

### 命令行

```bash
python main.py input.txt output.txt
python main.py input.txt output.txt -c config/rules.yaml
```

输出编码由 YAML 顶层 `output_encoding` 指定（默认 `utf-8`）；输入文件编码自动检测，换行符不做转换。

### 桌面界面

```bash
python ui/app.py
```

各页签用途见上表「界面里每个页签是做什么的」。打包后可直接运行 `dist/novel_tool.exe`。

### 高级模式（默认保守，细化策略按需开启）

「高级模式」面向觉得一键处理结果不符合预期、想手动调整规则的用户：

1. 选择小说后点「分析文件」，页面会先做格式体检：引号与省略号写法、未闭合/孤立引号、章节规模，以及是否检测到行首冒号台词或固定行宽软换行等特殊格式。
2. 右侧列出全部内置规则，初始全部勾选，每条带一句话简介；可以勾选/取消、上下移动调整顺序，点「查看说明」查看完整说明、配置和源码。
3. 体检结果会给出推荐项和原因；推荐只作建议，**必须点击“采用”才会修改本次草稿勾选**，不会自动改动默认勾选。
4. 右侧下方还有「说话人归属细化策略」，初始全部关闭：空行后纯言语标签段回接（补漏型·低风险）、叙述主语延续（补漏型·中风险）、两人对话轮换（实验型·中高风险）、沿用上一个说话人（实验型·高风险）。每条都显示说明和“本小说单独开启可补多少句”的试算示例；若试算有命中，左侧会出现“采用策略”按钮，**点击才会启用本次草稿**。这些策略只接管原本为 `[未知]` 的对白，不推翻已有明确证据的结论。
5. 静态硬冲突（缺少依赖规则、顺序非法、输出格式必需规则被关闭、启用细化策略但关闭说话人归属等）红色列在体检面板里，并禁用运行按钮，避免跑到一半才报错。
6. 文本级判定冲突只做保守提示：当同一引号片段同时命中方向相反的证据（如短引号 vs 尾置言语动词、言语动词 vs 非对话触发词/结构模板等），显示数量、示例和当前默认判法；程序**不会自动改优先级**，可调整词表或 `config/rules.yaml` 中 `quote_classify` 相关开关（`post_speech_verb`、`comma_trailing_dialogue`、`adjacent_dialogue`）后重新分析。
7. 特殊格式仍保持手动处理：高级模式只提示“检测到行首冒号/固定行宽软换行”并可跳转「特殊格式处理」，不会自动转换原文。
8. 点击「按当前方案运行」按本次草稿输出 YoVoice 故事模式结果，可另存 txt。本次方案只存在页面会话里，**不写回 `rules.yaml`，也不影响「一键处理」**；一键处理预设会显式锁死四条策略为关闭。

### 特殊格式处理（手动预处理）

主流程只处理标准小说文本，不会在运行时自动检测特殊格式。如果运行后发现大量对话没被识别、旁白被奇怪的换行截断，而原文是下面这类少见排版，可以先用对应小工具转换：

- **行首冒号台词转引号**：原文每句对话写成 `: 台词` 或 `：台词`；
- **固定行宽软换行合并**：原文按固定字数折行（常见于论坛/文库抓取文本），段落内部的回车只是排版换行。

操作步骤：

1. 切到「特殊格式处理」页，选择原始 txt；
2. 在「小工具」下拉框选择对应工具，例如「固定行宽软换行合并」；
3. 点「预览命中」，确认原文行和转换结果符合预期；
4. 点「转换并另存为…」，保存为 `原文件名_标准格式.txt`；
5. 转换结果会自动设为当前小说，直接切到「一键处理」运行即可。

固定行宽工具默认按“众数行宽至少 25 字、接近众数行宽的行占比至少 25%、密集行至少 8 行”判断；未检测到时不会命中，普通逐行小说不会受影响。合并时会去掉段内换行和行首缩进，保留段落间空行，输出统一使用 LF 换行。所有小工具都只改变表示形式，不推断说话人，也不会覆盖原始文件。

## 目录结构

```text
config/
  rules.yaml            规则链、各规则参数、词表引用
  editors.yaml          词表编辑页声明
  wordlists/            词表文本文件
core/
  rule_base.py          Rule 基类与 Context
  pipeline.py           YAML 配置加载与规则调度
  io.py                 编码检测、词表加载、原子写
  paths.py              开发/打包环境的路径解析
  text/                 核心层共享文本工具（core 与 rules 共用，依赖方向只允许 rules → core）
    quote_fragments.py  引号片段扫描（LIFO 配对）
    speech_utils.py     言语动词形式派生、排除区间与命中定位
    wordlist_ref.py     词表引用解析与报错文案
    apostrophe.py       英文撇号判定
    defaults.py         内置兜底词表（speech_verbs / pronouns 唯一副本）
rules/                  具体规则实现（每条规则一个主模块，判定优先级留在主模块）
  speaker_evidence/     说话人归属的证据子模块（按证据来源分文件，纯函数、不 import 主模块）
    pronouns.py         代词/称谓词匹配器
    window.py           段落窗口、引号内部打码与共享字符集
    names.py            人名/代词候选清洗与解析（定语守卫、兼语、最早提及、重叠告警）
    verb.py             证据 1：开引号前上下文里的言语动词
    comma.py            证据 2：逗号尾置台词前的分句主语
    colon.py            证据 3/4：冒号引导句主语与听者线索回填
    post_quote.py       证据 5：闭引号后紧邻叙述的主语
    narrative.py        证据 6：开引号前最后一个完整叙述句的主语
    aggressive.py       默认关闭的细化策略（标签段回接/主语延续/轮换/沿用上一说话人）
  quote_signals.py      引号分类的证据提取与后处理（窗口/模式/触发词/尾置标签/一致性传播）
  quote_conflict_scan.py 高级模式只读的保守冲突扫描（只统计同片段相反方向证据，不改裁决）
special_formats/        特殊格式处理工具箱（手动预处理，不进入主流程）
  base.py               小工具公共接口与预览/转换结果结构
  registry.py           小工具登记表；新增工具在这里追加
  tools/                每种特殊格式一个单一职责模块
    colon_dialogue.py   行首冒号台词转引号（: 台词 / ：台词 → 「台词」）
    soft_wrap_join.py   固定行宽软换行合并（把固定字数折行的段内换行合并成一行）
ui/
  app.py                Tkinter 主窗口入口
  pages/                页面与规则详情弹窗
  services/             配置读写、运行报告、规则说明等无界面逻辑
    strategy_catalog.py 高级模式细化策略目录（风险等级、说明与默认关闭）
    advanced_mode.py    高级模式体检、推荐、策略试算与运行覆盖
tests/                  unittest 单测（golden/samples_snapshot.json 为 26 个样例的行为快照）
  golden/
    samples_snapshot.json  26 个样例的输出与上下文哈希快照（golden 质量门）
    syn_baseline.json      syn_01~syn_10 聚合基线与质量门阈值（unknown/fallback 占比上限）
  test_golden_samples.py   逐字节锁定全部样例输出
  test_syn_baseline.py     syn 聚合基线快照与质量门
test_samples/           回归样例（真实章节，用于核对报告计数）
pyproject.toml          项目元数据与 ruff 配置
.github/workflows/ci.yml CI：ruff 检查 + 多平台/多 Python 版本单测
main.py                 命令行入口
build.bat               PyInstaller 打包脚本
```

## 规则链与配置

`config/rules.yaml` 主要字段：

- `output_encoding`：输出编码，默认 `utf-8`。
- `config.<规则名>`：该规则的参数，规则通过 `self.options(ctx)` 读取。
- `wordlists`：词表名到相对路径（相对 `config/` 目录）或内联字符串列表的映射；在 `Pipeline.from_config()` 时一次性加载。
- `pipeline`：有序的 `模块路径:类名` 列表，命令行和 `Pipeline.from_config()` 按它执行；界面「一键处理」改用内置预设规则链，不读取这里的启停和顺序（「高级模式」使用页面内草稿），但 `config` 与 `wordlists` 仍正常生效。禁用的规则写成注释行 `# [disabled] - 模块:类名`，YAML 解析时自动忽略。

默认启用顺序与作用：

| 规则 | 内部名 | 作用 |
| --- | --- | --- |
| 引号标准化 | `quote_normalize` | 把成对引号变体（含英文引号等）转换为统一风格 |
| 省略号标准化 | `ellipsis_normalize` | 把连续句点和省略号统一为指定形式 |
| 引号分类 | `quote_classify` | 定位引号片段并按上下文分类到 `ctx.classifications`（`dialogue` / `special` / `unknown`） |
| 说话人归属 | `speaker_attribution` | 为每条 `dialogue` 归属说话人到 `ctx.speakers`（优先级：言语动词 → 冒号引导句主语 → 冒号引导句听者线索回填 → 逗号尾置台词的前分句主语 → 引号后叙述 → 前一句叙述主语 → `[未知]`）；代词/称谓词保留实际词形，如 `我` → `[我]`、`爸爸` → `[爸爸]`、`老师` → `[老师]` |
| 说话人归并 | `speaker_alias` | 按 `config/speaker_aliases.yaml` 把用户认定的多个说话人标签统一成自定义输出名（`[未知]` 禁止参与） |
| Yovoice 格式输出 | `yovoice_formatter` | 只消费分类与归属结果。默认 `mode: story` 输出 YoVoice「故事模式」能识别的剧本格式：每行 `旁白：内容` 或 `角色：台词`，保留章节标题行，导入后每句对话直接带上说话人；不用再靠 YoVoice 猜“某某说”。`inline_map` 可把 `special` 引号替换成 `【…】` 等符号内联回旁白。旧版 `mode: tagged`（`[旁白]` / `[角色]` 标签）代码仍保留以兼容旧配置，但界面不再提供；纯文本输出 `output_text` 同样只保留代码兼容，不出现在界面输出格式中 |

> 会改变文本长度的规则（前面两条）必须排在 `quote_classify` 之前；每次 `Pipeline.run()` 都会清空 `report` / `classifications` / `speakers`，同一 `Pipeline` 实例可重复使用（`config` 与 `wordlists` 保留）。
>
> 运行期另有偏移完整性校验，顺序写错会直接报错而不是静默错位：`quote_classify` 在报告中记录分类时的 `text_length`；`speaker_attribution` 在 `apply` 开头要求该长度等于当前文本长度，且每条 `classifications` 的 `start`/`end` 均为整数并满足 `0 <= start < end <= len(text)`、按 `start` 排序后互不重叠，否则抛 `ValueError` 并提示检查两条规则之间的规则顺序。
>
> `speaker_attribution` 的 `colon_implied_attribution`（默认 `true`）控制一条保守启发式：当冒号引导句句首没有主语、但句中出现“对/向/瞪着 + 已知人名”的听者线索时，才从同句分句主语或同段上一完整叙述句回填说话人（候选不能是听者本人）；设为 `false` 可完全关闭。
>
> `speaker_attribution` 还有四条细化策略开关（`config/rules.yaml`，默认全部 `false`，高级模式按需开启，一键处理强制关闭）。它们只接管保守证据链落到 `fallback` 的对白，不推翻已有明确结论；全部关闭时输出和报告与旧基线完全一致：
> - `post_quote_tag_rejoin`：空行后紧邻纯言语标签段（如 `「你来了。」\n\n许嘉怡低声道。`）时回接该段主语；下一段必须短、无引号/冒号、无句内句号，最后分句以言语动词收尾且无否定词，“唐妩没动，低头收拾杯子。”这类动作段不算。
> - `narrative_subject_persistence`：紧邻引号的最后一句叙述没有任何人物名/代词时，沿用同段更早 1~2 个完整叙述句的主语；不跨空行；最后一句提到了人物但位置不是主语时不猜。
> - `turn_alternation_dialogue`：同一空行块恰好有两名明确参与者（已知说话人 + 叙述中的已知人名，排除代词）时，只对独立成段且无归属的对白按已知说话人交替补全；中途遇到无法确认的对白会断开锚点。
> - `inherit_previous_speaker`：高风险实验策略，所有剩余 `fallback` 沿用最近一个已知说话人（可跨空行/场景）；没有已知说话人时仍保留 `[未知]`。
> 只有开启至少一条策略时，报告才额外出现 `enabled_strategies`、`by_strategy`（各策略命中数），可读报告中显示“细化策略命中”；`matched_rule` 记 `strategy_<策略名>`。
>
> `speaker_attribution` 默认只读叙述文本，避免错误归属（`config/rules.yaml`，两个开关默认均为 `true`，单独设为 `false` 即恢复旧行为）：
> - `paragraph_boundary_clipping`：归属上下文（开引号前言语动词窗口、上一句叙述主语、闭引号后紧邻叙述）遇**空行段落边界**即截断，不从上一段借言语动词/叙述主语，也不跨段抓下一段听者反应；单换行不视为段落边界（可能是硬折行）。`comma_subject` 另有自带的同一空行守卫，不受此开关影响。
> - `mask_quote_interiors`：归属前把所有引号片段内部替换为空格（保留定界符与偏移），不从任何引号内部取人名、代词或言语动词——他人对白里的“你/我”以及 `special`/`unknown` 引号里的“X 说……”都不会再泄漏成说话人线索。
> 报告键相应增加 `paragraph_boundary_clipping`、`mask_quote_interiors`。
>
> `speaker_attribution` 的 `pronouns` 指向 `wordlists/pronouns.txt`（代词与称谓词表，覆盖人称代词、亲属称谓、职业/身份称谓、泛指人物，共 344 条），识别到哪个词就把该词原样写入 `speaker`，故事模式下作为 `我：…`、`爸爸：…`、`老师：…` 等角色名输出；旧版标签模式显示为 `[我]`、`[爸爸]`、`[老师]`。不配置时退回内置基础表，配置为空词表则关闭代词归属。调整词表无需改代码。
>
> Yovoice 故事模式输出说明：默认配置 `config.yovoice_formatter.mode: story` 会把每条对话写成 `角色：台词`，旁白写成 `旁白：内容`，章节标题行保持原样（YoVoice 会按它分章），像 `许嘉怡：` 这种重复的纯说话人标签会省略。全书只有一个说话人时旁白会标成 `叙述者：`，因为 YoVoice 要求整本至少出现两个不同角色名才启用剧本识别；如果行数或角色数仍达不到它的要求，会退回保留 `“引号”` 的小说格式，避免输出一堆 YoVoice 不认识的 `旁白：` 行。`story_format` 报告项会显示最终用的是 `script` 还是 `novel`。
>
> `quote_classify` 有两个归属类开关（`config/rules.yaml`，默认均为 `true`，单独设为 `false` 即恢复旧行为）：
> - `post_speech_verb`：识别闭引号后同一分句的标签动词（如 `「你什么时候来的？」许嘉怡问。`、`「……」她说，然后走开。`，右侧可带一个前导逗号），仅排在结构模板/触发词之后，用于接住原本会落 `short_quote`/`unknown` 的尾置标签，命中记 `post_speech_verb:<动词>`；
> - `comma_trailing_dialogue`：识别“逗号 + 台词”的尾置/行内台词（如 `递过去，「拿着，手都冻红了。」`，闭引号后同一行还有叙述也算，不再要求到行尾只剩空白），只改写原本 `unknown` 的片段，并排除 `写着/分别是/冒号/数量+字词` 等指称框架前分句、闭引号后紧跟 `以及/还有/和/与/及/或/、/；/;/等` 的列举接续（原因记 `list_after`）以及过短/纯符号内容，命中记 `comma_trailing`。
> 报告相应增加 `post_speech_verb_hits`、`post_speech_verb_rejected`、`comma_trailing_hits`、`comma_trailing_rejected` 四个键，便于观察命中和被排除词/框架/列举接续挡掉的情况。
>
> `speaker_attribution` 的 `comma_subject` 分支只作用于 `matched_rule == "comma_trailing"` 的片段：取逗号前同一句内离逗号最近的分句主语（允许跨单个硬换行，不跨句末标点/引号/冒号/空行）；命中的是人物名记 `comma_subject`，是代词/称谓词记 `pronoun`（保留原词形）。该分支不借用上下文链：分句主语解析不到时直接 `[未知]` / `fallback`，避免把上一句的说话人或引号后的听者反应错安到当前台词上。
>
> `speaker_attribution` 对所有直接取人名/代词的路径统一做“定语守卫”：`X的老师`、`她的老师` 这类结构不把 X 当说话人——`的` 后中心语是词表称谓且后面没有紧跟另一已知人名时，取中心语（记 `pronoun`，如 `许嘉怡的老师推门进来：…` → `[老师]`）；中心语不是称谓（`许嘉怡的声音`）或后接同位人名（`许嘉怡的同学唐妩`）则放弃并回退 `[未知]`。`许嘉怡的确说…` 中的 `的确` 不视为定语。
>
> `quote_classify` 另有相邻引号继承开关（`config/rules.yaml`，默认 `true`）：
> - `adjacent_dialogue`：当前引号紧贴（零间隙）在前一个已判 `dialogue` 的片段之后、且内容至少含一个文字或数字字符时，判 `dialogue` 并记 `adjacent_dialogue:<前段规则类别>`（如 `「真的？」「真的。」` 的第二段）。排在 `short_quote` 之后、`comma_trailing` 之前：一字短回应仍走 `short_quote`，纯标点引号（`「！」「——」`）不继承，前段是 `special`/`unknown` 也不继承；报告键 `adjacent_dialogue_hits`、`adjacent_dialogue_rejected`（`pure_punctuation` / `prev_unknown` / `prev_special`）。
>
> 引号配由 `core/text/quote_fragments.py` 负责：中文弯引号与直角引号走 LIFO 栈配对，闭引号只配最近的同族未闭合开引号，被外层包住的嵌套仍只算外层一个片段，跨行的合法台词（如硬折行折断的一对引号）照常配对。未闭合的开引号不再借用后文的闭引号吞并正文，原样留在文本中、不产生分类记录；它与找不到开引号的孤儿闭引号一起只在报告里计数 `unclosed_open` / `orphan_close`。
>
> 误判排除词表 `speech_verb_exclusions.txt` 只列固定非言语搭配（如 `摇旗呐喊`、`喝了一口`、`知道`、`疑问`、`小说`），不要把 `呐喊` 整词排除，否则 `呐喊着「……」` 会被漏判；该词表同时作用于左侧上下文窗口与右侧标签动词，避免 `我不知道。` 的 `道`、`他有个疑问。` 的 `问` 被当成言语动词。
>
> `quote_classify` 的左右上下文窗口（`context_chars` 与右侧模板窗口）按逻辑字符计数：`\r\n` 记作 1 个换行并归一为 `\n`，避免 CRLF 文本中的 `\r` 白占窗口预算，同一内容在 LF 与 CRLF 下分类结果一致。

## 新增一条规则

1. 在 `rules/` 新建模块，继承 `Rule`，声明 `name`、`title`（中文显示名，可选）和 `apply(text, ctx)`，并写类 docstring（GUI 规则详情直接显示它）。
2. 如需参数，在 `config/rules.yaml` 的 `config.<name>` 下增加配置；需要词表则在顶层 `wordlists` 中声明并在代码里读 `ctx.wordlists["键名"]`。
3. 在 `pipeline` 中按顺序加入 `rules.模块:类名`；如果只希望在界面中可见但暂不启用，写成 `# [disabled] - rules.模块:类名`。
4. 在 `tests/` 增加对应单测后运行全量测试。

## 运行测试

```bash
python -m unittest discover -s tests -t .
```

说明：`test_samples/` 下的样例章节用于回归测试（报告计数与样例文本对应）。如果该样例不适合随仓库分发，请替换为自备文本，并同步调整 `tests/test_ui_services.py` 中的计数断言。

## 质量门（lint + 测试 + 基线快照）

本地执行与 CI（`.github/workflows/ci.yml`）一致的两条命令：

```bash
python -m ruff check .
python -m unittest discover -s tests -t .
```

- **ruff**：配置在 `pyproject.toml`（`E/F/W/I/UP/B` 规则集，忽略 `E501` 行长；`build/`、`dist/`、`output/` 不检查）。
- **golden 快照**（`tests/test_golden_samples.py` + `tests/golden/samples_snapshot.json`）：锁定 `test_samples/` 全部 26 个样例的输出哈希与分类/归属/报告哈希，任何行为变化都会失败。
- **syn 聚合基线与质量门**（`tests/test_syn_baseline.py` + `tests/golden/syn_baseline.json`）：锁定 `syn_01`~`syn_10` 的聚合指标（当前：引号 316、unknown 7 = 2.22%、对白 297、fallback 74 = 24.92%），并按 `thresholds` 要求 `unknown_ratio ≤ 0.03`、`fallback_ratio ≤ 0.26`。
- **有意调整规则后更新快照**（PowerShell）：

```powershell
$env:NOVEL_TOOL_UPDATE_GOLDEN = "1"
python -m unittest tests.test_golden_samples tests.test_syn_baseline
Remove-Item Env:NOVEL_TOOL_UPDATE_GOLDEN
```

  更新不会自动放宽 `syn_baseline.json` 的 `thresholds`；如需放宽须人工评审后单独修改。
- **CI**：GitHub Actions 在 push 到 `main` / PR 时运行 ruff，并在 Ubuntu 与 Windows 的 Python 3.10、3.12 上运行全量单测；无显示环境（如 Linux 无 tkinter）时 Tk 页面测试自动跳过。

## 打包为 exe

```bash
python -m pip install -r requirements-dev.txt
build.bat
```

`build.bat` 依次尝试：

1. 环境变量 `PYTHON`（`python.exe` 的完整路径）；
2. Windows 的 `py -3` 启动器；
3. `PATH` 中的 `python`。

脚本会用 `python -m PyInstaller` 生成 `dist/novel_tool.exe`，并把可编辑的 `config/` 复制到 `dist/config/`；分发时请整体分发 `dist/` 目录。重复打包前请先关闭正在运行的 `novel_tool.exe`，否则清理旧 `dist/` 会失败。
