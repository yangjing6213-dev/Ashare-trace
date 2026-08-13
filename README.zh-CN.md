# AShareTrace｜A股循证研究

> 面向中国 A 股的可审计、证据优先研究工具。

<p align="center"><img src="docs/assets/asharetrace-cover-v2.png" alt="AShareTrace A股循证研究封面"></p>

## 新增：双周期证据比例与专业周线图

单只股票报告会分别展示未来 20 个完整交易日和未来 6 至 12 个月的
**证据加权情景比例**。看涨与看跌比例由固定权重、六角色核验结果和明确的
证据评分计算，不是随意填写。资料缺失会降低覆盖率，并让结果向
`50% / 50%` 收缩；它不是股价涨跌概率，也不是买卖建议。

HTML 报告还会展示最近五个交易日的专业 K 线图，包括开盘、最高、最低、
收盘、成交量、MA5、MA10、周涨跌、数据来源和新鲜度。图表可离线直接打开，
并保留五行精确数据表，方便普通用户核对数字。

[English](README.md)

## 用户能得到什么

AShareTrace 要帮助你回答一个实际问题：**这些 A 股信息是否有足够可靠的证据支持理解，还有哪些地方不能确定？**

你可以用它来：

- 为一只 A 股保存带时间的数据快照；
- 对比多个独立来源，而不是只相信一个数字；
- 把公司业绩、估值输入、行情证据、公告和风险放在同一份研究记录里；
- 清楚看到哪些事实已经核验、用了什么来源、什么时候取得数据；
- 得到一份普通浏览器可以打开的 HTML 报告，以及一份便于保存和复查的 JSON 记录；
- 在重要事实缺失时得到 `insufficient_data`，而不是得到编造的数字或看似肯定的答案。

每次 A 股分析都必须生成一份独立 HTML 报告，即使用户没有单独提出 HTML
要求。报告保留准确的股票术语，但第一次出现时会用白话解释；系统内部状态码、
角色编号和问题代码只保留在 JSON 核对记录中，不直接堆到普通用户面前。交付前
必须在桌面端和手机端浏览器尺寸下检查中文、来源链接、排版和页面错误。

它适合个人研究、学习、准备咨询问题、核对数据说法，或保存一份带日期的研究记录。它不承诺股票会上涨或下跌。

## 五分钟看到第一份报告

你需要 Git 和 Python 3.11 或更高版本。下面的示例使用仓库内固定的模拟数据，不访问实时行情，不需要券商账户。

```powershell
git clone https://github.com/yangjing6213-dev/Ashare-trace.git
cd ashare-trace
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/example-report.html
Start-Process (Resolve-Path .ashare-agent/example-report.html)
```

macOS 或 Linux 使用 `source .venv/bin/activate` 激活环境。报告是一个普通的本地 HTML 文件，用浏览器打开后，可以查看证据列表、核验结果、风险和数据缺口。仓库示例是人为固定的模拟数据，不能当作当前行情或真实研究结论。

## 换成你要研究的 A 股

真实研究时，请同时写明股票代码和交易所，例如上海使用 `603266.SH`，深圳使用 `000001.SZ`，北京使用当前有效的 `920xxx.BJ`。Tushare Token 只能设置在自己的私有终端环境中，不能粘贴到提示词、提交、Issue 或报告里。

```powershell
$env:TUSHARE_TOKEN = "<your-private-token>"
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
# 报告命令接收已通过校验的 analysis-v1 文件：
ashare-agent report analysis.json --format html --output research-report.html
```

开始前请先写明数据截止时间，例如 `2026-08-02 15:00 Asia/Shanghai`，并说明你要求的数据新鲜度。结果会列出来源 URL、获取时间、截止时间、新鲜度和未解决的数据缺口。JSON 保留精确状态码，HTML 则用普通用户能看懂的中文说明这些状态。

## 在 Codex 中使用

如果你使用 Codex，可以直接调用仓库 Skill：

```text
$a-share-super-agent

请研究 603266.SH（上交所）。
数据截止时间：2026-08-02 15:00 Asia/Shanghai。
目标：用普通语言说明证据、估值假设、风险和数据缺口。
输出：始终生成带来源和新鲜度的独立 HTML 报告；股票术语第一次出现时附白话解释。
保持 research_only，不要输出订单或买卖指令。
```

Skill 会自动协调研究步骤。你不需要理解内部六个角色，只需要提供 A 股身份、数据截止时间、问题和希望得到的结果。

## 它不会做什么

AShareTrace 不连接券商，不下单或模拟下单，不移动资金，不索取账户凭证，不保证收益，也不能替代持牌投资顾问。核验失败会显示为 `insufficient_data`，不会被悄悄转换成 0、中性判断或方向性买卖文本。

AShareTrace 是一个面向中国 A 股的本地优先、仅研究用途的可审计研究工具包和 Codex Skill。它校验证据来源与数据血缘，强制执行三轮独立验证，生成安全的独立 HTML 报告，并可选择调用单独安装的 MiroFish 侧车生成明确标记为 `synthesized_scenario` 的合成情景。

本项目是研究与决策支持工具，不是投资服务。它只支持中国 A 股，不连接券商、不提交或模拟订单、不移动资金、不索取账户凭证、不保证收益，也不会把情景文字包装成价格概率。

范围边界（保留英文审计短语）：`not a complete stock adviser`、`not a forecasting system`、`not an authoritative capital-flow source`、`not a commercial data service`、`not an order execution product`。

## 名称与兼容性

- `AShareTrace` 是公开项目名称和 GitHub 仓库名称。
- 中文公开名称是 `A股循证研究`。
- Python 分发名继续保留为 `ashare-ai-agent`。
- Python 导入包继续保留为 `ashare_ai_agent`。
- CLI 命令继续保留为 `ashare-agent`。
- Codex Skill 调用名继续保留为 `$a-share-super-agent`。
- 运行时产物目录继续保留为 `.ashare-agent`。

这些技术标识暂不修改，以保持向后兼容。本次只改变公开品牌和仓库地址。

## 文档导航

- [项目总览](docs/project-overview.md)：功能、数据来源、CLI、输出和边界。
- [仓库文件地图](docs/repository-map.md)：目录职责和兼容规则。
- [API 与 CLI 契约](docs/api-contract.md)：稳定命令和 JSON 信封。
- [数据来源](docs/data-sources.md)：供应商、第一方来源、截止时间、新鲜度和许可。
- [架构说明](docs/architecture.md)：快照、六角色、风险否决和可选侧车。
- [安全说明](docs/security.md)：威胁模型、保留策略和密钥边界。
- [报告语言与 HTML 交付规范](docs/report-language-guide.md)：股票术语的白话解释、内部状态翻译和浏览器检查。
- [通用 GitHub 项目说明模板](docs/github-project-template.md)：后续仓库的文档模板。
- [GitHub 账号迁移](docs/migration/github-account-migration.md)：权威项目源、Skill 交付路径，以及确定新仓库地址后需要更新的文件。

## 架构流程图

下面同时提供 GitHub 原生 Mermaid 流程图和稳定的 SVG 版本。GitHub 会直接渲染 Mermaid；SVG 便于其他 Markdown 阅读器和打包预览使用。

```mermaid
flowchart LR
    A["A-share code + exchange"] --> B["Source adapters"]
    B --> C["Evidence contract"]
    C --> D["data-snapshot-v1"]
    D --> E["Three validation rounds"]
    E --> F["Six-role coordinator"]
    F --> G["Risk veto"]
    G --> H["orchestration-v1"]
    H --> I["Safe HTML / JSON report"]
    D --> J["Optional MiroFish sidecar"]
    J --> K["synthesized_scenario only"]
    G -. "critical gap" .-> L["insufficient_data"]
```

<p align="center"><img src="docs/assets/architecture-flow.svg" alt="AShareTrace 证据优先研究流程图"></p>

[Mermaid 源文件](docs/assets/architecture-flow.mmd) · [SVG 流程图](docs/assets/architecture-flow.svg) · [封面](docs/assets/asharetrace-cover-v2.png)

### 项目视觉说明

<p align="center">
  <img src="docs/assets/asharetrace-workbench.png" alt="AShareTrace 离线优先研究工作台" width="32%">
  <img src="docs/assets/asharetrace-risk-gates.png" alt="AShareTrace 证据边界与风险门槛" width="32%">
  <img src="docs/assets/asharetrace-research-flow.png" alt="AShareTrace 可审计 A 股研究流程" width="32%">
</p>

## 可审计数据快照流程

仅在私有进程环境中设置 `TUSHARE_TOKEN`；CLI 不提供 token 参数，也不会把它写入输出。按以下固定顺序运行：

```powershell
ashare-agent source-check --json
ashare-agent collect 603266.SH --output snapshot.json --json
ashare-agent research snapshot.json --output orchestration.json --json
ashare-agent report examples/603266.SH/analysis.json --format html --output report.html
```

核心数据契约为 `data-snapshot-v1`；快照会记录 `raw_hash -> snapshot_hash -> input_hash -> evidence_hash` 的证据链。`personal_noncommercial`、`provider_derived`、`review_required`、`insufficient_data` 和 `research_only` 是输出中的关键安全与来源标记。

公告证据抽取使用 `official_filing_extraction`，并要求 seven fields：`code`、`exchange`、`fiscal period`、`cut-off`、`freshness`、`source URL`。完整记录还包括 `retrieved_at` 与 `original unit`；缺少关键字段必须返回 `insufficient_data`，风险审计可触发 `risk veto`，所有输出保持 `research_only`。

公告事件适配器使用 `official_announcement_event`，当前仅做 `title_metadata_only` 分类，并记录 `code`、`exchange`、`cut-off` 与 `freshness`。它只接受 `first-party` 证据，不把标题推断升级为事实；缺失或冲突时返回 `insufficient_data`，而不是方向性结论。

## 能力矩阵

| 能力 | 默认离线 | 网络/密钥 | 边界 |
| --- | --- | --- | --- |
| 校验 A 股 JSON 证据 | 是 | 无 | 契约通过不等于事实已核验 |
| 重算受支持指标 | 是，采用 Decimal 语义 | 无 | 输入仍需人工核查来源 |
| 强制三轮验证 | 是 | 无 | 关键失败必须 `insufficient_data` |
| 生成情景种子 | 是 | 无 | 基础证据冻结并绑定哈希 |
| 生成独立 HTML | 是 | 无 | 离线安全与基础无障碍门禁；不是完整 WCAG 审计，也不是原生完整 UZI |
| MiroFish dry run（演练） | 是 | MiroFish/LLM/Zep 调用均为零 | 只生成本地基础产物 |
| 执行合成情景 | 否，必须主动选择 | 本地侧车可能调用 LLM/Zep | 必须确认；不得作为证据/概率/订单 |
| 券商/订单/资金操作 | 不支持 | 未实现 | 永久不在范围内 |

## 安装

支持 Python 3.11、3.12 和 3.13，建议使用虚拟环境。

```powershell
git clone https://github.com/yangjing6213-dev/Ashare-trace.git
cd ashare-trace
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[test,build]"
```

Linux/macOS 的激活命令是 `source .venv/bin/activate`。只使用运行时的用户可以直接安装仓库或构建后的 wheel，不需要测试/构建 extras。

在 Windows 上，把刚构建的 wheel 和 sdist 分别安装到两个全新虚拟环境：

```powershell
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

Linux/macOS 也应把全新安装环境放在仓库之外：

```bash
python -m build
install_root="$(mktemp -d "${TMPDIR:-/tmp}/ashare-agent-dist.XXXXXX")"
python -m venv "$install_root/wheel"
"$install_root/wheel/bin/python" -m pip install "$(find dist -maxdepth 1 -name '*.whl' -print -quit)"
"$install_root/wheel/bin/ashare-agent" --help
python -m venv "$install_root/sdist"
"$install_root/sdist/bin/python" -m pip install "$(find dist -maxdepth 1 -name '*.tar.gz' -print -quit)"
"$install_root/sdist/bin/ashare-agent" --help
```

仓库内 Skill 位于 `skills/a-share-super-agent`。需要六角色、三轮验证的 A 股研究时，在 Codex 中显式使用 `$a-share-super-agent`。

## 第一次离线运行

生成报告前，先运行确定性的六角色协调器：

```powershell
ashare-agent research analysis.json --output orchestration.json --json
```

即使证据被拒绝，该命令仍会写出 `orchestration-v1` 审计包络。任一必需角色
证据不足、critical issue、验证轮次失败或不可逆风险否决，都会返回
`insufficient_data` 和 exit code 3。当前版本尚不是完整的基本面或新闻数据产品；
默认新闻/政策角色会保持失败关闭，直到安装 first-party provenance-tagged news
and policy adapter。MiroFish 仍为可选能力，只能运行在已冻结基础分析的下游。

仓库包含 `examples/603266.SH/analysis.json` 固定合成契约样例，它不是真实行情。

```powershell
ashare-agent validate examples/603266.SH/analysis.json --json
ashare-agent seed examples/603266.SH/analysis.json --output .ashare-agent/603266-seed.md --json
ashare-agent report examples/603266.SH/analysis.json --format html --output .ashare-agent/603266-report.html
ashare-agent mirofish run examples/603266.SH/analysis.json --output-dir .ashare-agent/run --json
```

以上命令不会调用 MiroFish、LLM 或 Zep。真实生成的 HTML 路径是 `.ashare-agent/603266-report.html`；dry run 还会生成 `.ashare-agent/run/analysis.json` 与 `.ashare-agent/run/report.html`。

Windows 打开方式：

```powershell
Start-Process (Resolve-Path .ashare-agent/603266-report.html)
```

Linux 打开方式：

```bash
xdg-open "$(pwd)/.ashare-agent/603266-report.html"
```

本文不放虚构截图；页面内容应以实际生成文件及其证据限制为准。

## 完整 CLI 示例

查看帮助：

```powershell
ashare-agent --help
ashare-agent mirofish --help
ashare-agent mirofish run --help
ashare-agent mirofish validate-resume --help
```

先做基础校验，再要求真实独立证据以获得情景资格：

```powershell
ashare-agent validate analysis.json
ashare-agent validate analysis.json --require-independent --json
```

获取仅包含事实、不生成投资建议的 A 股双源行情：

```powershell
ashare-agent quote 603266.SH --json
```

该命令只访问固定的腾讯与新浪 HTTPS 地址，禁用重定向和环境代理，保留两份原始观测且不会对冲突价格求平均。若无法核验两份独立、当前有效的观测，则返回退出码 3 和 `status: insufficient_data`。这只代表行情证据通过门禁，不代表投资结论已经核验。

实际运行或商业使用前，请阅读[行情数据源与使用边界](docs/data-sources.md)，其中包含当前北交所代码必须使用 `920xxx.BJ` 的要求。

生成确定性种子和 HTML：

```powershell
ashare-agent seed analysis.json --output .ashare-agent/scenario-seed.md --json
ashare-agent report analysis.json --format html --output .ashare-agent/report.html
```

检查仅本机侧车，并执行零网络演练：

```powershell
ashare-agent mirofish health --base-url http://127.0.0.1:5001 --config-file ..\MiroFish\.env --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --json
```

Health JSON 分开报告服务存活、本地配置存在性和可选模拟就绪状态。配置存在不等于供应商已连通；只有需要只读侧车状态检查时才同时提供 `--project-id` 与 `--simulation-id`。health 不创建图谱，也不向 LLM/Zep 发送数据。

检查种子且同意外部披露后，才执行可选侧车：

```powershell
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --max-rounds 5 --timeout-seconds 1800 --json
```

需要“情景缺失即失败”，或从本地 manifest 恢复时：

```powershell
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --require-scenario --json
ashare-agent mirofish validate-resume analysis.json .ashare-agent/run/run-manifest.json --json
ashare-agent mirofish run analysis.json --output-dir .ashare-agent/run --execute --confirm-external-data --resume .ashare-agent/run/run-manifest.json --json
```

`validate-resume` 是离线、只读的证据/manifest 身份与内部恢复状态检查。它不会连接 MiroFish，也不能证明恢复出的侧车资源确实属于本次运行；替换 manifest 或执行恢复前，必须先完成 `docs/mirofish-setup.md` 中的正向证据核验。

正常示例故意不使用 `--allow-remote`。只有在明确审核 HTTPS 端点、理解隐私边界并确认本次披露后才能考虑它。

## A 股与三轮验证边界

任何带方向性的研究结论都必须完成：

1. 来源与时效：证券身份、交易所、来源/URL、生效与抓取时间、复权、单位、健康状态；
2. 跨源与计算一致性：两个真正独立的关键行情源，重算指标并解释冲突；
3. 风险与对抗审计：空头案例、失效条件、流动性、政策/事件风险、敏感性和 A 股制度约束。

`verified` 要求三轮全部通过且无重大冲突；`verified_with_limits` 保留非关键警告；关键项失败必须返回 `insufficient_data`，不得把缺失数据变成 0、中性或交易建议。

A 股约束包括交易所身份、T+1、不同板块/ST 涨跌停、停复牌、手数、公司行动、佣金/印花税/滑点、流动性、时点数据和中国官方披露/政策来源。多智能体一致或模拟结果不能制造高置信度。

## 架构与产物

任何模拟前都先校验并冻结基础报告。来源、计算、三轮结果、风险、结论、置信度和 `research_only` 控制属于不可变基础命名空间。可选输出只能添加到独立的 `scenario` 命名空间，必须标记 `synthesized_scenario` 并匹配证据哈希。

MiroFish 不可用、超时、返回非法内容或违反策略时，情景会降级/拒绝，基础分析保持不变。详见[架构](docs/architecture.md)和 [CLI/API 契约](docs/api-contract.md)。

默认产物：

- `.ashare-agent/run/analysis.json`：基础报告与通过校验的可选情景；
- `.ashare-agent/run/report.html`：转义后的独立报告；
- `.ashare-agent/run/scenario-seed.md`：受限情景请求；
- `.ashare-agent/run/run-manifest.json`：本地恢复状态。

这些生成文件默认被 Git 忽略，但可能含敏感研究或提供方元数据。

## 可选 MiroFish 侧车

MiroFish 固定在提交 `60757b3c825d577a1d7a86ab1ba6d5c21f51c261`。请在仓库外单独安装，并作为独立 AGPL-3.0 进程运行；不要把它的代码复制、vendor 或 import 到本 MIT 适配器。

把 `.env.example` 复制到固定版本 MiroFish 仓库根目录并命名为不受 Git 跟踪的 `.env`。经审阅的侧车源码读取以下字段，并且服务必须只绑定回环地址：

```dotenv
FLASK_HOST=127.0.0.1
FLASK_PORT=5001
LLM_API_KEY=replace_me
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL_NAME=gpt-4o-mini
ZEP_API_KEY=replace_me
```

从匹配的 LLM 服务商账户获取密钥；上述已审阅示例使用 [OpenAI API keys](https://platform.openai.com/api-keys)。可选的 DashScope 兼容组合可从[阿里云百炼/Model Studio 控制台](https://bailian.console.aliyun.com/)取得。`ZEP_API_KEY` 来自 [Zep app](https://app.getzep.com/)。密钥、base URL 和模型名必须属于同一个提供商，并只保存在私有 `.env` 中。LLM/Zep 调用可能产生较高费用和外部数据披露；请审阅计费、隐私、区域、保留期、训练/数据使用及其他条款。

适配器不会读取侧车 `.env`，离线命令也不需要密钥。用 `--base-url http://127.0.0.1:5001` 显式选择端点。详见 [MiroFish 安装](docs/mirofish-setup.md)。

## 隐私与安全

不要把密钥、账户/持仓、个人信息或非公开研究写入提交和 issue。`--confirm-external-data` 表示你理解本次执行可能把证据上传至 MiroFish，并把图材料发送给 LLM/Zep；它只适用于当前已检查的载荷和当前运行。

禁止绑定 `0.0.0.0`。限制产物文件权限，避免同步盘/公共目录，制定保留期限并在不再需要时删除。终端与 HTML 具有清洗保护，但它只是纵深防御。详见[安全说明](docs/security.md)。

适配器采用 MIT；MiroFish 采用 AGPL-3.0 且保持进程分离。其余上游项目采用锁文件记录的许可证；行情、新闻、提供商和模型条款与代码许可证相互独立。见 [UPSTREAM_LOCK.json](UPSTREAM_LOCK.json)。

## 603266.SH 样例限制

内置的天龙股份样例是固定、合成、非实时、未经独立外部核验、非预测且不得用于交易的 fixture。`.invalid` URL 不代表真实提供商。它只演示 schema、重算、警告状态、报告与离线 dry run；不得靠猜测刷新，也不得描述为当前 603266.SH 研究。真实研究必须重新取得第一方/合规来源并独立核验。

## 故障排查

- `scenario eligible: false`：用 `--require-independent` 检查真实来源独立性；内置样例本来就不具备该资格。
- 退出码 2/3：检查 schema、证据、时间戳、HTTPS 来源、独立组、单位、计算与三轮结果。
- 退出码 4：保留回环 URL；远端必须显式 `--allow-remote` 且使用 HTTPS。
- 退出码 5/6：检查固定版本侧车和本地 manifest；除非指定 `--require-scenario`，基础结果仍保持有效。
- 退出码 7：确认输出目录可写且内容满足 HTML 安全校验。
- Windows 中文乱码：使用支持 UTF-8 的终端；JSON 输出保持 ASCII-safe。
- 不要绕过门槛来“跑绿”；应补齐证据或返回 `insufficient_data`。

## 测试与构建

```powershell
python -m pytest -q
python -m build
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
python -X utf8 "$codexHome\skills\.system\skill-creator\scripts\quick_validate.py" skills/a-share-super-agent
```

Linux/macOS 优先使用 `CODEX_HOME`，未设置时回退到当前用户的 Codex 目录：

```bash
if [ -n "${CODEX_HOME:-}" ]; then
  validator="$CODEX_HOME/skills/.system/skill-creator/scripts/quick_validate.py"
else
  validator="$HOME/.codex/skills/.system/skill-creator/scripts/quick_validate.py"
fi
python -X utf8 "$validator" skills/a-share-super-agent
```

CI 覆盖 Windows、Ubuntu 与 Python 3.11/3.12/3.13，构建 wheel/sdist，先在全新虚拟环境安装 wheel，再在另一个全新虚拟环境安装 sdist，并运行离线控制台 smoke test。

## 贡献

保持改动小而可追溯，坚持先写失败测试再做最小实现，最后运行全套测试。禁止提交 `.env`、生成报告/manifest、缓存、上传文件、构建产物或上游源码。更新 `UPSTREAM_LOCK.json` 前重新审计许可证、提交、数据条款与安全边界。安全问题应使用合成复现，并在可用时走私密渠道。

## 路线图（Roadmap）

- 增加更多可再分发、独立核验的 A 股证据适配器，同时保持来源门槛；
- 增加公司行动和不同板块规则的可复现时点测试语料；
- 在现有文档、标题层级、表格和图片确定性检查基础上，继续扩展离线契约 fixture 与 HTML 无障碍覆盖；
- 永远保持情景可选、非权威、进程分离。

路线图不包含券商连接、订单执行、资金移动、保证收益或情景概率。
