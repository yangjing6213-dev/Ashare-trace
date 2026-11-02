# AShareTrace｜A 股循证研究

> 将 A 股研究材料、来源与未解决的数据缺口整理成可追溯的 HTML 报告和 JSON 记录。

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white) [![MIT](https://img.shields.io/badge/MIT-yellowgreen?style=flat-square)](LICENSE)


![AShareTrace 项目封面](assets/portfolio-promo-2026-11-02/cover-zh.jpg)

[English README](README.en.md) · [English cover](assets/portfolio-promo-2026-11-02/cover-en.jpg) · [English overview](assets/portfolio-promo-2026-11-02/overview-en.jpg)

这是一个面向个人研究与学习的 A 股循证工具。你提供股票代码、数据截止时间和问题，它会整理可核对的来源、事实、风险与数据缺口。它不是投资顾问，也不提供买卖指令。

[安装与示例](#六安装与快速开始) · [在 Codex 中使用](#七如何使用) · [限制](#十注意事项与常见问题)

## 一、这个项目是什么？

AShareTrace 是 Python 命令行工具与 Codex Skill 的组合，用于整理单只 A 股的研究证据。它会检查来源与新鲜度，记录事实和未解决的问题，并输出可在浏览器查看的 HTML 报告及便于复查的 JSON。

研究中缺少关键数据时，结果应明确标为 <code>insufficient_data</code>。报告中的“证据加权情景比例”并非股价涨跌概率，也不是投资建议。

## 二、先看效果

![AShareTrace 研究流程概念示意](assets/portfolio-promo-2026-11-02/overview-zh.jpg)

> AI 概念插画：表现“研究材料—来源核对—人工复查—报告”的思路，不是实际行情、真实投资结论或软件截图。

仓库包含固定的 <code>examples/603266.SH/analysis.json</code> 示例。它用于演示基础流程，不代表当前行情或真实研究结果。运行后可在本地浏览器打开独立 HTML 报告。

## 三、适合谁用？

### 特别适合
- 希望整理 A 股资料来源、数据时间和风险缺口的个人研究者。
- 想学习如何把不同来源材料放入一份可复查研究记录的人。
- 需要保留带来源与时间戳的 HTML/JSON 研究资料的人。

### 不适合
- 想要自动下单、交易信号、确定性涨跌预测或收益保证的人。
- 需要替代持牌投资顾问或券商服务的人。
- 不愿核对数据截止时间、来源新鲜度和报告限制的人。

## 四、你会得到什么？

一次研究可以输出一份普通浏览器可打开的独立 HTML 报告和一份便于保存、复查的 JSON 记录。文件会说明来源 URL、取得时间、数据截止时间、新鲜度、证据核验情况和未解决缺口。具体图表以当前代码与输入数据为准。

结果是研究材料整理，不是买卖建议；HTML 与 JSON 可以继续保存和复查。

## 五、它能帮你解决什么问题？

研究资料常常来自公告、行情、财务和估值页面，数字的时间点和来源不容易同时记清。AShareTrace 将来源、时间、核验情况与数据缺口放在同一份研究记录里，方便回看“这条判断依据是什么”。

工具不替你判断个人风险承受能力、资产状况或投资目标。你仍需检查来源、数据截止时间与报告内容，并对任何金融决策负责。

## 六、安装与快速开始

需要 Git、Python 3.11 或更高版本，以及能运行本地命令的终端。基础示例使用仓库内固定模拟数据，不访问实时行情，也不需要券商账户。真实数据采集可能需要配置数据源凭据；不要把 Token 写进提示词、仓库或报告。

在 PowerShell 中运行：

```powershell
git clone https://github.com/yangjing6213-dev/Ashare-trace.git
cd Ashare-trace
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/example-report.html
Start-Process (Resolve-Path .ashare-agent/example-report.html)
```

如果浏览器打开本地报告，说明示例流程生成了 HTML 文件。POSIX 系统激活虚拟环境的命令见 [项目 README 英文版](README.en.md)。

以下离线命令还可以生成场景种子和模拟运行目录；不调用 MiroFish、LLM 或 Zep：

```powershell
ashare-agent seed examples/603266.SH/analysis.json --output .ashare-agent/603266-seed.md --json
ashare-agent mirofish run examples/603266.SH/analysis.json --output-dir .ashare-agent/run --json
```

<details>
<summary>维护者：构建、独立安装与 Skill 校验</summary>

仓库 CI 配置覆盖 Windows、Ubuntu 和 Python 3.11、3.12、3.13，先测试，再分别在仓库外的全新虚拟环境安装 wheel 和 sdist（clean-installs the wheel；clean-installs the sdist）。这描述检查流程，不代表当前所有检查已通过。

PowerShell：

```powershell
python -m pip install -e ".[test,build]"
python -m pytest -q
python -m build
$installRoot = Join-Path ([IO.Path]::GetTempPath()) ("ashare-agent-dist-" + [guid]::NewGuid().ToString("N"))
$wheelEnv = Join-Path $installRoot "wheel"
$sdistEnv = Join-Path $installRoot "sdist"
python -m venv $wheelEnv
$wheel = (Get-ChildItem dist\*.whl | Select-Object -First 1).FullName
$wheelPython = Join-Path $wheelEnv "Scripts\python.exe"
$wheelAgent = Join-Path $wheelEnv "Scripts\ashare-agent.exe"
& $wheelPython -m pip install $wheel
& $wheelAgent --help
python -m venv $sdistEnv
$sdist = (Get-ChildItem dist\*.tar.gz | Select-Object -First 1).FullName
$sdistPython = Join-Path $sdistEnv "Scripts\python.exe"
$sdistAgent = Join-Path $sdistEnv "Scripts\ashare-agent.exe"
& $sdistPython -m pip install $sdist
& $sdistAgent --help
```

POSIX Shell：

```bash
python -m pip install -e ".[test,build]"
python -m pytest -q
python -m build
install_root="$(mktemp -d "${TMPDIR:-/tmp}/ashare-agent-dist.XXXXXX")"
python -m venv "$install_root/wheel"
"$install_root/wheel/bin/python" -m pip install "$(find dist -maxdepth 1 -name '*.whl' -print -quit)"
"$install_root/wheel/bin/ashare-agent" --help
python -m venv "$install_root/sdist"
"$install_root/sdist/bin/python" -m pip install "$(find dist -maxdepth 1 -name '*.tar.gz' -print -quit)"
"$install_root/sdist/bin/ashare-agent" --help
```

若已安装 Codex 自带的 Skill Creator，可用 UTF-8 模式校验 Skill。PowerShell 会优先使用你设置的 Codex 目录，否则使用当前用户目录：

```powershell
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
python -X utf8 "$codexHome\skills\.system\skill-creator\scripts\quick_validate.py" skills/a-share-super-agent
```

POSIX Shell：

```bash
if [ -n "${CODEX_HOME:-}" ]; then
  validator="$CODEX_HOME/skills/.system/skill-creator/scripts/quick_validate.py"
else
  validator="$HOME/.codex/skills/.system/skill-creator/scripts/quick_validate.py"
fi
python -X utf8 "$validator" skills/a-share-super-agent
```

</details>

## 七、如何使用？

研究真实标的前，明确股票代码及交易所、数据截止时间和希望回答的问题。如果使用 Codex，可调用仓库内的 Skill，并提供自己的研究范围：

```text
$a-share-super-agent
请研究 603266.SH（上交所）。
数据截止时间：<填写日期、时间与时区>。
请用普通语言整理证据、估值假设、风险和数据缺口；保持 research_only，
始终生成带来源与新鲜度的独立 HTML 报告，不要输出订单或买卖指令。
```

将股票代码、交易所和截止时间替换成自己的研究对象；若使用真实数据源，只在本机私有终端环境设置 Token。研究完成后用浏览器查看 HTML，并核对来源链接、时间、新鲜度和数据缺口。

如果使用 Codex，可以调用 <code>$a-share-super-agent</code>，提供股票代码、交易所、截止时间、问题和输出要求。调用方式见仓库 Skill 文档。

### 使用可追溯的数据快照

确认数据源可用性与许可后，再采集真实数据。Tushare 凭据只通过私有进程环境变量 `TUSHARE_TOKEN` 提供，不写进命令参数、提示词、输出文件或仓库。

```powershell
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
```

采集输出遵循 `data-snapshot-v1`，保留 `raw_hash -> snapshot_hash -> input_hash -> evidence_hash` 的证据链；六个研究角色使用同一快照。研究命令输出 `orchestration-v1`，即使证据不足也保留记录。缺少必需角色、关键核验失败或风险否决时，结果维持 `insufficient_data`，退出码为 3；它不是一份完整的基本面或新闻数据产品。

数据许可必须单独核查：Tushare 默认标记 `personal_noncommercial`；公开行情或交易所资料标记 `review_required`；资金流字段为 `provider_derived`，不代表权威逐笔资金流。默认不允许将这些资料直接转发给外部服务。

<details>
<summary>可选：连接 MiroFish 场景推演服务</summary>

基础报告不需要 MiroFish。此扩展是独立的 AGPL-3.0 服务，不包含在本仓库的 MIT 源码中；安装与启动按 [MiroFish 配置说明](docs/mirofish-setup.md) 执行。CLI 不会自动安装、配置或启动该服务。

只在 MiroFish 仓库根目录的私有 `.env` 配置以下变量，示例值不是凭据：

```dotenv
FLASK_HOST=127.0.0.1
FLASK_PORT=5001
LLM_API_KEY=replace_me
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL_NAME=gpt-4o-mini
ZEP_API_KEY=replace_me
```

根据所选服务取得密钥，例如 [OpenAI API 密钥入口](https://platform.openai.com/api-keys) 与 [Zep 控制台](https://app.getzep.com/)。使用前核对费用、许可和将要离开本机的数据。以下健康检查仅适用于已启动的本机服务；未显式启用执行的 `run` 默认是离线 dry run：

```powershell
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --config-file ..\MiroFish\.env --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --json
ashare-agent mirofish validate-resume --help
ashare-agent mirofish validate-resume analysis.json .ashare-agent/run/run-manifest.json --json
```

这里的 `analysis.json` 应替换为已核验的基础研究文件。`validate-resume` 只做离线、只读的恢复清单核验，不证明外部资源归属，也不授予执行权限。场景推演位于冻结基础分析的下游，不能覆盖原始证据或解除风险否决；实际联网执行、资料外传与付费调用须按配置说明确认。

</details>

## 八、项目工作流程

明确股票身份与研究问题 → 设定数据截止时间和新鲜度要求 → 获取或导入资料 → 核验来源与证据 → 生成 JSON 记录和 HTML 报告 → 人工检查结论、风险与缺口。

项目负责整理证据和生成报告；数据源可用性、输入质量和最终判断需要你检查。只有在来源和数据质量允许时才应得出研究结论。

### 报告交付约定

每次 A 股分析都必须生成独立 HTML 报告（Every A-share analysis ends with a standalone HTML report），包括资料不足的情况。使用 Skill 的 AI Agent 或维护者还需在浏览器中检查桌面端和手机端显示；这是一项交付检查，不是 CLI 自动完成的能力。HTML 使用普通语言解释术语、来源和缺口，JSON 保留内部状态码。

周度蜡烛图（weekly candlestick）应覆盖最近五个已完成交易日，并附 MA5、MA10 和成交量。情景窗口为 20 个已完成交易日、6 至 12 个月；证据加权情景比例不是经过校准的预测概率。

### 官方材料与证据边界

- **财报核验 `official_filing_extraction`**：将一份确切的上交所、深交所或北交所官方年报与一个确切版本的 Tushare 利润表核对七个字段（seven fields）。交接记录股票代码（code）、交易所（exchange）、财年期间（fiscal period）、原始单位、来源链接（source URL）、截止时间（cut-off）、获取时间与新鲜度（freshness）。报告、表格、单位或版本不明确，或存在不一致时，保留 `insufficient_data` 和不可逆风险否决（risk veto），研究始终为 `research_only`。
- **公告事件 `official_announcement_event`**：确定性分类交易所公告标题与元数据，范围是 `title_metadata_only`，不是正文解读、情绪分析、政策结论或价格影响预测。记录 code、exchange、cut-off、freshness。即使标题分类完成，也不能自动清除公司行动状态、risk veto 或 `insufficient_data`；第一方政策证据缺口仍需保留。

字段与失败处理详见 [数据来源](docs/data-sources.md)、[接口约定](docs/api-contract.md) 和 [架构说明](docs/architecture.md)。

## 九、项目目录结构

- <code>examples/603266.SH/analysis.json</code>：固定模拟研究示例。
- <code>docs/data-sources.md</code>：数据来源说明。
- <code>docs/api-contract.md</code>：输入和输出约定。
- <code>docs/security.md</code>：安全边界。
- <code>docs/</code>：报告、架构和使用说明。
- <code>src/</code>：Python 命令行工具与核心逻辑。
- <code>.ashare-agent/</code>：按命令生成的本地报告目录，不是仓库固定内容。

## 十、注意事项与常见问题

- **示例报告是实时行情吗？** 不是。固定示例数据仅用于说明和验证流程。
- **报告里的比例是股价概率吗？** 不是。它是证据加权情景比例，不是涨跌概率或买卖信号。
- **需要 Tushare Token 吗？** 固定样例不需要；真实数据采集可能需要数据源凭据，按数据源说明配置。
- **会连接券商或执行交易吗？** 不会。它不下单、不移动资金，也不读取券商凭据。
- **数据不完整怎么办？** 查看报告列出的来源、新鲜度和缺口；必要时保留 <code>insufficient_data</code>，不要把缺失数据当作零。
- **它可以替代投资顾问吗？** 不可以，也不保证收益。不要仅依据工具输出作投资决定。
- **如何处理 Token？** 只在本机私有环境设置，不要提交到仓库或放入共享报告。

源代码采用 [MIT License](LICENSE)。

### 当前能力边界

本项目不是完整股票顾问（not a complete stock adviser）、不是预测系统（not a forecasting system）、不是权威资金流来源（not an authoritative capital-flow source）、不是商业数据服务（not a commercial data service）、不是下单执行产品（not an order execution product）。这些限制也适用于使用 Skill 得到的报告。

隐私方面，基础离线流程不上传数据；启用可选外部服务前需要检查资料许可、费用与传输范围。令牌、原始供应商数据、官方 PDF 和运行产物不应提交。详见 [安全与隐私](docs/security.md)。

故障排查：命令找不到时检查虚拟环境是否激活；示例验证失败时先保留原始文件并查看 CLI 错误；外部服务不可达时先检查本机监听地址和配置，不跳过证据验证。资料不足不是可忽略的报错，不要用零值或推演结果填平缺口。

## 十一、版本说明

当前 README 未在此处列出可核实的发布版本号。请以仓库发布记录和实际代码为准；示例日期或 README 更新时间不代表软件版本。

贡献前请运行测试与构建，保留离线示例、许可证边界和不可逆风险否决。路线图中的后续数据适配与覆盖扩展不能视为已实现功能；具体范围以代码、测试和 [架构说明](docs/architecture.md) 为准。

## 十二、相关项目

无。当前说明不推荐没有明确集成关系的其他作品。

## 十三、关于作者

**Enhe（恩禾）｜产品设计师 · 一人公司实践者 · AI Builder**

用 AI 打造一人公司。

- GitHub：[yangjing6213-dev](https://github.com/yangjing6213-dev)
- X / Twitter：[Amenenhe_ai](https://x.com/Amenenhe_ai)
- 网站：[恩禾 ENHE AI](https://www.enhe-tech.com.cn/)
- 微信：Hu-Amen
- 邮箱：[amen.enhe@gmail.com](mailto:amen.enhe@gmail.com)

## 十四、继续探索

这个项目尝试把“研究结论背后的材料和时间点”保留下来，方便未来复查。如果你也在用 AI 整理资料、搭建研究工作流或把想法做成工具，可以到 [恩禾 ENHE AI](https://www.enhe-tech.com.cn/) 继续看看。

