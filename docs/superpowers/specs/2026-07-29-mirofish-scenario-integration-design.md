# MiroFish 情景推演集成设计

日期：2026-07-29
状态：方案 A 已批准，待规格复审
目标仓库：`hqwzhu/ashare-ai-agent`

## 1. 背景与定位

本项目面向 A 股研究与决策支持。MiroFish 擅长基于种子材料构建群体行为模拟，但不具备原生 A 股行情、复权、交易日历、财务估值、交易成本、回测偏差控制或概率校准能力。因此，MiroFish 不能作为行情事实来源、股价预测器或交易执行器。

本设计采用已批准的“可选 API 边车”方案：A 股智能体先完成事实收集和三轮验证，再把冻结的证据与明确假设转换为 MiroFish 情景种子；MiroFish 只产生合成情景，最后由 A 股风险审计层重新校验并纳入研究报告。

## 2. 目标

1. 提供可安装的 Python 包和命令行工具，用于验证 A 股分析 JSON 契约和确定性计算、生成 MiroFish 种子包并规范化模拟结果。契约校验不宣称能证明来源内容真实。
2. 通过本地 HTTP API 可选连接 MiroFish，不复制或修改 MiroFish 源码。
3. 强制区分事实、计算、假设、合成情景和意见，禁止模拟内容覆盖已验证证据。
4. 默认 dry-run；没有显式授权时不发起 LLM、Zep 或 MiroFish 任务。
5. MiroFish 不可用时安全降级，不影响基础 A 股研究流程。
6. 提供机器可验证的契约、自动化测试、中英文项目说明和 603266.SH 示例。

## 3. 非目标

- 不连接券商，不提交或模拟提交真实订单，不管理资金或索取交易凭证。
- 不承诺收益，不将 Agent 投票、文本情绪或群体共识转换为上涨概率。
- 不输出未经校准的精确未来股价、确定性买卖点或自动仓位指令。
- 不在本仓库 vendor、fork 或重新分发 MiroFish 源码。
- 首个版本不实现实时行情抓取、全市场选股、组合优化或完整回测引擎。

## 4. 方案比较

### 方案 A：可选 API 边车（采用）

主项目保留独立许可证，通过本地 API 调用单独运行的 MiroFish。优点是边界清晰、可降级、维护成本较低，并降低 AGPL 代码混合风险。代价是用户需要单独安装和运行 MiroFish。

### 方案 B：复制或深度修改 MiroFish

集成更紧，但会引入 AGPL-3.0 传播、升级同步、依赖体积和安全维护问题，不采用。

### 方案 C：只提供文档和手工提示词

实现最少，但无法形成可验证的数据契约、错误处理和产品化接口，不采用。

## 5. 总体架构

```text
已验证 A 股分析 JSON
  -> EvidenceGate：校验结构、来源元数据、计算一致性和三轮检查记录
  -> ScenarioSeedBuilder：分离事实、假设、缺口和冲击变量
  -> MiroFishClient（可选）：健康检查、任务提交、轮询和结果读取
  -> ScenarioNormalizer：统一标记 synthesized_scenario
  -> ScenarioRiskAuditor：检查越权结论、证据冲突和风险遗漏
  -> ReportRenderer：先验证基础分析和情景契约，再安全渲染 JSON / HTML
```

核心原则是单向覆盖：验证事实可以约束情景，情景永远不能改写验证事实。

## 6. 模块与仓库结构

```text
src/ashare_ai_agent/
  evidence.py             # A 股分析输入和三轮验证门禁
  scenario_seed.py        # 安全种子 Markdown/JSON 生成
  mirofish_client.py      # 可选 HTTP API 客户端和轮询
  scenario_contract.py    # 合成情景标准化与审计
  report.py               # 安全、离线的 HTML 报告渲染与验证
  cli.py                  # validate、seed、health、run 命令
skills/a-share-super-agent/
  SKILL.md                # 产品内置的 A 股研究技能说明
  references/             # 工作流、风险、报告和 MiroFish 边界
schemas/                  # 输入、种子和情景 JSON Schema
examples/603266.SH/       # 明确标为示例、非实时预测的数据
templates/report.html     # 本项目模板，不是 MiroFish 原生 HTML
tests/                    # 单元和契约测试
docs/                     # 架构、安全、部署和使用说明
README.md
README.zh-CN.md
pyproject.toml
.env.example
LICENSE
```

实现遵循最小可用范围；首版不增加数据库、Web 前端、任务队列或新的 Agent 框架。

## 7. 数据契约

### 7.1 输入证据

输入使用带 `schema_version` 的扩展 A 股报告契约，并完整保留以下基础命名空间：`instrument`、`as_of`、`market_status`、`sources`、`price_checks`、`validation_rounds`、`risk`、`conclusion` 和 `execution`。情景只能写入新增的 `scenario` 命名空间，不得修改或删除基础字段。

基础契约至少强制：

- 证券代码与 SH/SZ/BJ 交易所匹配，所有分析时间使用带偏移量的 `Asia/Shanghai` 时间。
- `instrument.name` 为非空字符串，`instrument.market` 固定为 `A_SHARE`。
- `market_status` 只能是 `open/closed/call_auction/suspended/unknown`，并记录交易日、停牌与公司行动状态。
- 每个来源提供 `id/provider/url/retrieved_at/effective_at/status`，同时记录复权方式、币种和单位。
- 至少两个相互独立的 HTTPS 来源必须为 `status: ok`。
- 拒绝未来日期、无日期、静默缓存、未知来源、明文金融证据、TLS 校验关闭或来源状态失败的数据。
- 关键行情由两个独立来源核对证券名称、价格、昨收和交易日期；交易日必须一致，价格相对差不超过 0.5%。
- 公司行动、停牌、复权或单位冲突未解决时，`conclusion.status` 必须是 `insufficient_data`。
- 风险必须包含研究期限、假定损失承受能力、至少三个 `key_risks`、至少一个 `invalidator`、量化或明确有界的 `adverse_scenario`，以及任何置信度降级的具体原因。
- 三轮验证 ID 必须准确为 `provenance_freshness`、`cross_source_consistency`、`risk_calculation_review`；每轮状态只能是 `pass/warn/fail` 且 `evidence` 非空。
- `execution.mode` 必须为 `research_only`，且 `broker_connected` 和 `order_submission` 必须为 `false`。

`conclusion.status` 只能是 `verified`、`verified_with_limits` 或 `insufficient_data`，`conclusion.confidence` 只能是 `high/medium/low/insufficient`。只有三轮验证均完成且关键门禁通过时，才允许前两种状态；非关键缺口使用 `verified_with_limits` 且置信度不能为 `high`，关键缺口必须使用 `insufficient_data` 和 `confidence: insufficient`。

EvidenceGate 必须从 `calculations` 的原始输入实际重新计算并比对结果，而不只是检查字段存在；复核单位、正负号、报告期间、股本/股份数和复权口径。任何不一致必须进入冲突列表；影响关键结论且无法解释时，状态必须为 `insufficient_data`。

实现必须通过现有 `skills/a-share-super-agent/scripts/validate_analysis.py`，或由新验证器提供逐项等价的回归测试。扩展契约采用严格版本策略：v1 对已定义对象拒绝未知字段，未知 `schema_version` 直接返回可诊断错误，不静默忽略或降级解析。

本工具只能验证契约、来源元数据和可重复计算，不能仅凭输入 JSON 的自报状态证明来源真实。输入必须携带验证方法、执行者/系统和验证时间；缺少外部独立核验时，适配器记录 `not_independently_verified: true`。真实 `--execute` 默认拒绝该状态，dry-run 仍可输出缺口诊断。

只有满足上述门禁的 `verified` 或 `verified_with_limits` 报告可以进入情景层。`scenario.status` 可使用 `not_requested`、`ready`、`completed`、`degraded`、`unavailable` 或 `rejected`，但这些状态不能替换基础 `conclusion.status`；情景成功也不能提升基础报告的置信度。

### 7.2 情景种子

种子包包含六个不可混淆的区块：

- `verified_facts`：带来源 ID 的冻结事实。
- `calculations`：保存原始输入、公式、单位、结果和来源 ID 的可复算项目。
- `assumptions`：用户或模型明确声明的假设。
- `known_gaps`：缺失、冲突或过期信息。
- `scenario_questions`：需要模拟的事件传播、利益相关方响应和二阶影响。
- `opinions`：与事实和计算隔离的研究判断。

种子使用规范化 UTF-8 JSON 生成稳定证据哈希：固定字段排序、明确时间格式，哈希不包含生成时间等易变字段。情景只能引用冻结事实 ID 和证据哈希；与事实冲突时必须拒绝情景。种子不得包含 API 密钥、账户信息、未脱敏个人数据或确定性交易指令。

### 7.3 情景输出

标准输出至少包含：

- `type: synthesized_scenario`
- `source_system: mirofish`
- `schema_version` 和从安装清单显式配置的 MiroFish 完整提交 SHA
- 任务和模拟标识
- 生成时间与输入证据摘要哈希
- LLM 提供方、模型标识、关键参数和实际资源限制
- 情景叙述、支持/反对机制、可观察触发器和失效条件
- `not_probability: true`
- 数据缺口、模型限制和风险审计结果

MiroFish 输出不能作为双源行情之一。禁止字段包括 `guaranteed_return`、`order_instruction` 以及未有校准方法支撑的 `up_probability`。

## 8. MiroFish API 适配

适配器以已审计的 MiroFish 提交 `60757b3c825d577a1d7a86ab1ba6d5c21f51c261` 为兼容基线，默认基址为 `http://127.0.0.1:5001`。MiroFish 没有可靠的版本查询接口，因此提交 SHA 必须来自用户配置或安装清单，不能从 `/health` 或包版本推断。

固定提交的协议如下：

```text
GET  /health                                  # 仅 Flask 存活
POST /api/graph/ontology/generate             # 同步 multipart，返回 project_id 和本体
POST /api/graph/build                         # 返回 task_id
GET  /api/graph/task/{task_id}                # pending/processing/completed/failed
POST /api/simulation/create                   # 返回 simulation_id
POST /api/simulation/prepare                  # 返回 task_id 或 ready
POST /api/simulation/prepare/status           # POST JSON，不是 GET
POST /api/simulation/start
GET  /api/simulation/{id}/run-status
POST /api/report/generate
POST /api/report/generate/status              # POST JSON，不是 GET
GET  /api/report/{report_id}                  # 原生 markdown_content
```

本体接口要求至少一个 PDF/MD/TXT 文件和 `simulation_requirement`，可选 `project_name` 与 `additional_context`。适配器把安全种子渲染为临时 Markdown 后使用 multipart 上传，并在完成或失败后按保留策略清理。

客户端把就绪状态分成三层：

1. `liveness`：`GET /health` 成功，只证明 Flask 存活。
2. `configuration_readiness`：dry-run 只检查本地配置清单；只有显式 `--execute` 才允许受控探针确认 LLM、Zep 和兼容提交。
3. `simulation_readiness`：目标项目、图谱、模拟和 OASIS 运行阶段满足当前操作条件。

当前 MiroFish 正常启动前会校验 LLM 和 Zep 密钥；缺少密钥时后端可能直接退出，因而 `/health` 也不可访问。适配器必须把“无法连接”与“存活但能力未就绪”分开报告。

报告生成前必须确认模拟 `runner_status` 为 `completed` 或 `stopped`、项目图谱仍为 `graph_completed`，且 Zep 图谱写入已结束；HTTP 409 作为未满足门禁处理，不盲目重试。

MiroFish 的任务管理部分保存在进程内存。后端重启或任务 404 时，适配器不能直接判定业务失败，而应根据已持久化的本地运行清单尝试恢复：图谱查询 `GET /api/graph/project/{project_id}`，准备任务按 `simulation_id` 调用状态接口，报告查询 `GET /api/report/by-simulation/{id}` 或已有 `report_id`。首版提供 `--resume`，但不实现采访和全量动作抓取。

真实运行命令需要 `--execute` 显式开关。默认命令只生成种子和执行本地校验。保守默认限制为：种子上传不超过 1 MiB、模拟轮数默认 5 且硬上限 20、总轮询时间不超过 30 分钟、有限重试且禁止自动重复提交；提高限制必须显式确认。所有实际限制写入审计记录。

## 9. A 股与风险约束

每个最终研究结果必须执行三轮验证：

1. 来源与时效：核对证券身份、交易所、时间、复权、币种、单位和来源安全性。
2. 跨源与计算：关键行情至少双源一致，重新计算派生指标并解释冲突。
3. 风险与对抗：检查空头情景、失效条件、流动性、政策、事件、模型敏感性和数据缺口。

同时把代码/交易所匹配、`Asia/Shanghai` 时区、交易日和停牌状态写入 Schema 与负面测试。系统输出仅用于研究与决策支持。MVP 不输出仓位和时机建议，因此不尝试机械编码不同板块、ST 状态和上市阶段的涨跌幅细则；若未来增加此类能力，必须先实现动态规则、T+1、整手、流动性和交易成本校验。

情景风险审计必须拒绝：

- 把模拟共识描述为事实或统计概率。
- 使用未来信息反向污染证据截止时间。
- 省略重大利空、数据缺口或相反情景。
- 用合成内容替代公告、财报、行情或政策原文。
- 生成券商连接、订单提交或保证收益表述。

基础分析验证结果具有最高优先级。情景执行成功不得把 `insufficient_data` 提升为可行动结论，也不得把非关键数据缺口悄然删除。

## 10. 安全、隐私与许可证

- 本项目计划使用 MIT 许可证；MiroFish 保持独立安装并受其 AGPL-3.0 许可证约束。
- README 明确说明 API 边车不等于许可证豁免，商业发布前需要独立法律审查。
- `.env`、密钥、上传材料、运行缓存、Zep 数据和 MiroFish 任务输出默认加入忽略规则。
- `.env.example` 只保留占位符；测试确认仓库不存在真实密钥模式。
- 向 Zep Cloud 或其他第三方发送材料前，必须告知外部数据传输和隐私风险。
- 日志不得记录 Authorization 头、API 密钥或完整敏感种子材料。
- 默认只允许回环地址，禁用重定向、URL 内凭据和环境代理。非本地端点必须同时使用 HTTPS、`--allow-remote` 和独立确认，并由部署方提供访问控制；本地 HTTP 只用于边车传输，不能作为金融证据来源。
- MiroFish 默认 API 无认证、CORS 较宽且可绑定 `0.0.0.0`。部署说明要求 `FLASK_HOST=127.0.0.1`、`FLASK_PORT=5001`、`FLASK_DEBUG=false`，不得直接暴露公网。
- 上传材料会保存到 MiroFish 本地目录，图谱材料会发送到 Zep Cloud；说明文档必须列出任务产物、日志和上传目录的保留与手动清理方法。上游 traceback 在展示前必须清洗。

## 11. 错误与降级

- MiroFish 未启动、能力未就绪或 API 超时：写入 `scenario.status: unavailable`，保留基础分析和可渲染报告。
- 输入验证失败：写入适配器错误 `evidence_rejected` 和具体字段路径，不调用外部服务，不改变基础 `conclusion.status`。
- 中途任务失败：写入 `scenario.status: degraded`、任务阶段、稳定错误码和恢复建议，不把缺失结果当作中性情景。
- 模拟结果违反安全合同：写入 `scenario.status: rejected`，不把情景正文纳入最终报告。
- 未提供 LLM/Zep 密钥：dry-run 可正常使用，真实运行给出配置指引。

默认 `run` 在情景失败但基础报告成功保存时返回退出码 0，并向 stderr 输出降级警告；只有使用 `--require-scenario` 时，情景不可用、失败或被拒绝才返回非零退出码。JSON 模式下 stdout 只输出机器结果，诊断信息进入 stderr。稳定退出码固定为：`0` 成功或允许的安全降级、`2` 参数/契约版本错误、`3` 证据拒绝、`4` 网络或端点策略失败、`5` MiroFish 上游失败、`6` 情景安全审计拒绝、`7` 报告渲染或验证失败。

## 12. CLI 使用草案

```powershell
ashare-agent validate examples/603266.SH/analysis.json
ashare-agent seed examples/603266.SH/analysis.json --output scenario-seed.md
ashare-agent report examples/603266.SH/analysis.json --format html --output report.html
ashare-agent mirofish health --base-url http://127.0.0.1:5001
ashare-agent mirofish run examples/603266.SH/analysis.json --execute --resume
```

前四个命令不需要把投资材料发送到第三方。`run --execute` 会在启动前显示外部服务、数据持久化、费用和合成情景提示；自动化环境需要显式确认参数。`--require-scenario` 可把安全降级改为强制失败。

## 13. 验证与测试

### 自动化测试

- 证据契约：有效输入通过；未来日期、混合交易日、双源价差超限、HTTP/TLS 关闭、未知来源、公司行动未决、代码/交易所不匹配、缺少 adverse scenario 或三轮验证时失败。
- 种子生成：事实、假设和缺口保持分区，输出稳定且不泄漏密钥。
- 客户端：使用 mock HTTP 覆盖真实方法和路径、同步 multipart 本体、成功轮询、任务丢失恢复、409 门禁、超时、失败和异常响应。
- 情景审计：拒绝概率伪装、保证收益、订单指令和事实覆盖。
- HTML：固定执行“基础分析验证 -> 情景契约验证 -> HTML 渲染 -> HTML 验证”，自动转义所有非信任文本，禁止远程脚本与资源，并覆盖 XSS 测试。若复用 UZI 适配器，必须标记 `UZI Task 5 safe adapter`，不得伪造投资者面板或复用其他证券缓存。
- CLI：dry-run 默认无外部网络调用；验证稳定退出码、stdout/stderr 分离、安全降级和 `--require-scenario`。
- 敏感信息：扫描常见 API 密钥和 `.env` 文件。
- 打包：使用 Python 3.11-3.13、setuptools 构建后端和 `ashare-agent` console entry point；在 Windows/Linux 上构建 wheel/sdist，并在干净虚拟环境安装后运行 smoke test。
- 契约版本：验证 `schema_version`、未知字段策略、枚举、时间格式和向后兼容错误；冻结时钟后验证规范化 JSON 与哈希确定性。

### 完成前的发布三道门禁

1. 代码与契约验证：完整测试、静态检查、包构建和 CLI smoke test。
2. 集成验证：对本地 MiroFish 执行健康检查；若引擎条件允许，执行受控端到端任务，否则明确记录未验证边界。
3. 对抗与发布验证：审计许可证、隐私、密钥、降级、风险措辞和 Git diff，再推送 GitHub。

## 14. 验收标准

1. 在 Python 3.11-3.13 的干净环境安装构建后的 wheel，并成功运行 CLI 帮助、验证、种子、HTML 报告和 health 命令。
2. 默认 dry-run 不调用 MiroFish、LLM 或 Zep。
3. 未通过三轮验证、缺少独立核验声明或关键证据门禁失败的分析不能通过真实 `--execute` 进入情景模拟。
4. 所有 MiroFish 结果均带 `synthesized_scenario`、`not_probability` 和研究用途声明。
5. MiroFish 不可用时基础分析和 HTML 报告不被阻断；`--require-scenario` 行为和退出码可重复验证。
6. 自动化测试全部通过，仓库未检测到真实密钥或运行缓存。
7. 中英文 README 清楚说明安装、配置、使用、架构、风险、隐私、许可证和限制。
8. 603266.SH 示例明确使用固定示例数据，不声称实时性或预测准确性。
9. HTML 报告离线、自包含、自动转义，并明确区分验证事实和合成情景。
10. 适配器协议与固定 MiroFish 提交的真实端口、方法、路径和状态门禁一致。
11. 变更经过独立风险审计后提交并推送到 `hqwzhu/ashare-ai-agent`。

## 15. 已知限制

- 群体模拟的可重复性受 LLM 温度、模型版本和外部服务状态影响。
- 情景发生频率不是统计概率，不能直接用于仓位或收益计算。
- 没有历史事件校准和样本外验证前，不宣称预测优势。
- MiroFish 原生报告为 Markdown；HTML 由本项目独立安全渲染，不代表 MiroFish 原生能力。
- 首版重点是安全集成和产品契约，不替代专业数据终端、量化回测或持牌投顾服务。
