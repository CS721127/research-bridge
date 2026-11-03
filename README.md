# ResearchBridge（原 RecordBridge）

**项目正在转型**：从采购业务多文档核对，转为面向个人科研的**研究证据与可复现性核验**。
目标是把分散的科研文件连接成“研究主张 → 实验配置 → 实际运行 → 输出指标 → 原始证据”的可追溯链，并用工具检查它是否成立。

- 迁移审查与方案：[MIGRATION_AUDIT.md](MIGRATION_AUDIT.md)
- 当前可用：Phase 1 命令行工具 [researchbridge/](researchbridge/README.md)（只读、确定性、本地运行）
- 研发记录：[docs/researchbridge/DEVLOG.md](docs/researchbridge/DEVLOG.md)

```bash
services/api/.venv/bin/python -m researchbridge check <你的实验目录>
```

以下是转型前 RecordBridge（采购核对）的说明，代码保持原样、测试照常可跑，快照标签 `recordbridge-v0.2`。

---

## RecordBridge（转型前）

基于证据的多文档业务处理 Agent。首个场景：报价单（PDF）、采购单（XLSX）和送货单（图片）之间的采购核对。
完整立项计划见 [docs/plan.md](docs/plan.md)。

**当前状态：v0.2 进行中（本地运行）。** 一条完整流程可以重跑：导入材料 → 解析并保留来源 → 调查 → 人工澄清 →
重新核对 → 批准指定版本 → 导出并验证。v0.2 已加入登录与组织隔离、数据库任务队列与独立 worker、
数据库迁移和 PostgreSQL 支持。以下指标只来自 8 个合成开发批次，不是测试集结果。

## 快速开始

需要 Python 3.11+、Node 20+、Tesseract（macOS：`brew install tesseract`）。

```bash
python3 -m venv services/api/.venv
```

```bash
services/api/.venv/bin/pip install -r services/api/requirements.txt
```

```bash
npm --prefix apps/web install
```

```bash
cp .env.example .env
```

启动 API（端口 8000）和前端（端口 5173），各开一个终端：

```bash
services/api/.venv/bin/uvicorn app.main:app --app-dir services/api --host 127.0.0.1 --port 8000 --reload
```

```bash
npm --prefix apps/web run dev
```

如果 8000 端口已被别的项目占用，可把 API 换到其他端口，并用 `RB_API` 告诉前端，例如
`RB_API=http://127.0.0.1:8010 npm --prefix apps/web run dev`。

打开 http://localhost:5173 ，注册一个账号（会同时创建你的组织），从样例批次导入一个案件，点击“开始核对”。
首次启动会自动执行数据库迁移。

### 账号与组织

- 注册时创建新组织并成为管理员；组织之间的案件、材料、证据、导出和已确认事实互不可见（跨组织访问一律返回 404）。
- 密码用 scrypt 加盐哈希；登录会话的令牌只以哈希形式存库，通过 httpOnly cookie 传递。
- 账号建好后可在 `.env` 中设 `ALLOW_REGISTRATION=false`，之后用命令行建号（在 `services/api` 下运行，会提示输入密码）：

```bash
.venv/bin/python -m app.cli create-user someone@example.com
```

### PostgreSQL 与独立 worker（可选）

默认使用 SQLite，核对任务由 API 进程内的 worker 线程执行。需要更接近部署的形态时：

```bash
docker compose -f deploy/docker-compose.yml up -d
```

在 `.env` 中设置 `DATABASE_URL=postgresql+psycopg://recordbridge:recordbridge-dev@localhost:5433/recordbridge`
和 `JOB_RUNNER=worker`，再单独启动一个或多个 worker（在 `services/api` 下运行）：

```bash
.venv/bin/python -m app.worker
```

任务存于 `jobs` 表，用条件更新认领，同一任务只会被一个 worker 执行；运行中每 5 秒心跳。worker 崩溃后，
心跳超时（默认 90 秒）的任务会自动重新排队，从最后的检查点继续（已解析的材料不重解析、不重复建记录）；
连续失败 3 次则标记失败。表结构由 Alembic 迁移管理（`services/api/migrations/`）。

### 模型调查（可选）

没有任何 key 时使用固定顺序的规则工作流。在 `.env` 中配置 key 后，调查阶段由模型通过工具驱动：读取证据、检索规则和目录、
为每个未决问题撰写澄清问题、写总结和供应商沟通草稿。

- **NVIDIA（免费，推荐先用）**：在 https://build.nvidia.com 申请 key，填入 `NVIDIA_API_KEY`。默认模型
  `deepseek-ai/deepseek-v4.1-flash`，走 OpenAI 兼容接口（[agent/nvidia.py](services/api/app/agent/nvidia.py)）。
- **Anthropic Claude（付费）**：填入 `ANTHROPIC_API_KEY`，默认 `claude-opus-5-5`，支持视觉模型重新解析，
  启用服务端 refusal fallback（[agent/llm.py](services/api/app/agent/llm.py)）。

两者都配置时默认用 NVIDIA（`LLM_PROVIDER` 可改）。

**用量保护**：每次模型请求都记入 `llm_calls` 表。默认每分钟最多 20 次、每天最多 300 次、每个案件最多 12 轮
（NVIDIA 免费层据报道约为每分钟 40 次、每天 1 万次）；收到 429 时不重试，超时或 5xx 等待 8 秒后重试一次（超时 300 秒）。用量记在独立的 `var/llm_usage.db`，应用和评测共用同一上限。达到任一上限时停止调用模型，
由规则工作流完成该案件。侧边栏显示今日请求数。

无论哪个模型调查，结论都由确定性的 [reconcile.py](services/api/app/reconcile.py) 在最后重新计算：模型可以影响调查过程，
不能直接决定“已核实/存在差异/信息不足”，也不能自行确认匹配或单位换算（只有用户能确认事实）。

## 工作区能做什么

- **材料**：上传或补交修订版；按内容哈希建版本，旧版本保留为历史；格式与魔数校验，拒绝宏文件。
- **解析与证据**：PDF 文本层（页、字符区间）、XLSX（工作表、单元格、公式与缓存值分开）、图片 OCR（逐词边框与置信度）。
  证据抽屉中直接高亮原文位置。
- **核对**：SKU/目录别名匹配（模糊相似只给候选）、单位换算（只认目录、文档或人工确认）、单价、数量、行金额、小计、
  覆盖（缺送/多送/未报价）、重复行、单号引用。全部使用 Decimal。
- **澄清**：箱规未知、模糊品名等问题生成待确认卡片；回答可限于本案件或保存为供应商范围事实，后续案件自动复用；可撤销。
- **版本与批准**：每次输入变化生成新的结果版本并显示变化项；批准绑定输入哈希，材料或事实变化后旧批准自动失效。
  有未解决项时必须显式勾选“保留为未解决项”才能批准。
- **导出**：CSV / XLSX / JSON（含证据索引、批准信息与保留问题），幂等键防重复，写入后回读验证 13 项一致性。
- **工作量面板**：本组织的待处理案件、无需人工即得出结论的比例（与依赖人工确认、仍待补充的商品并列显示）、
  处理用时 P50/P90、人工修正、差异与待确认问题类型、模型调查的兜底次数。
- **轨迹与恢复**：每次工具调用、模型轮次、状态转换都有记录；worker 或服务中断后任务自动重新排队，从检查点继续（已解析材料不重解析、不重复建记录）。

## 目录

```
apps/web/              React + TypeScript + Vite 工作区
services/api/app/      FastAPI 服务
  parsing/             pdf.py, xlsx.py, image.py（Tesseract）, table.py（共用表格重建）
  reconcile.py         确定性核对引擎
  services.py          案件、版本、事实、结果版本、澄清、批准
  agent/               tools.py（工具与服务端约束）, runner.py（编排/规则工作流）, llm.py（Claude 循环与视觉解析）
  exporter.py          导出与 verify_delivery
  auth.py              账号、密码哈希、登录会话
  jobs.py, worker.py   数据库任务队列与独立 worker
  cli.py               管理命令（建号、列出用户）
services/api/migrations/  Alembic 数据库迁移
deploy/                本地 PostgreSQL（docker compose）
packages/rules/        采购规则包（版本化）
data/catalog/          供应商商品目录
data/sample_batches/   Agent 可见的样例材料（由 scripts/generate_samples.py 生成）
evals/cases/           标准答案（Agent 不可见）
evals/graders/         独立 grader
```

## 测试与评测

```bash
services/api/.venv/bin/python -m pytest services/api/tests -q
```

同一套测试也可以在 PostgreSQL 上跑（会清空该库的 schema，只用测试库）：

```bash
TEST_DATABASE_URL=postgresql+psycopg://recordbridge:recordbridge-dev@localhost:5433/recordbridge_test services/api/.venv/bin/python -m pytest services/api/tests -q
```

```bash
services/api/.venv/bin/python evals/graders/grade.py
```

grader 用每个批次预设的“有来源答案”回答澄清，比较最终差异、商品状态与案件状态，并把逐批原始结果写到
`experiments/results/`。加 `--mode nvidia`（免费层，受上述上限保护）或 `--mode claude`（付费）用模型跑同一批次。

当前（规则工作流，8 个合成开发批次）：8/8 批次成功，差异 precision 1.0 / recall 1.0，关键漏错 0，包括修订版送货单后的重新核对。
批次覆盖：完全一致、单价差异、部分交付与修订版、箱规未知、金额错误、公式无缓存、模糊品名、计划外商品、文档伪指令、
重复行、超量送货、漏送、未报价、SKU 与品名冲突、引用旧单号、无文本层扫描件。
样本很小、与开发同源（批次和标准答案由同一人设计），不能外推。生成脚本输出逐字节可复现。

NVIDIA `deepseek-ai/deepseek-v4.1-flash`（2026-10-31，免费层）：所有运行的最终结果都正确（8/8 批次，差异 precision/recall 1.0，
关键漏错 0）——结论由确定性代码判定，模型失败时由规则工作流完成，所以这说明的是安全性，不是模型能力。模型本身的表现：

- 能独立完成调查：读取证据、查目录、为模糊品名写出具体澄清问题、识别并忽略文档伪指令、写出准确的总结和供应商草稿。
- 免费接口慢且不稳定：成功请求平均约 48 秒、最长约 240 秒；累计 125 次请求中 7 次超时、6 次 HTTP 500，没有触发 429。
  首轮完整评测 11 次运行中 5 次因此中途回退规则工作流。
- 观察到的模型问题及处理：在 12 轮内反复做近似检索而不结束（加入剩余轮数提示后，B02 两次运行都由模型完成）；
  推理耗尽输出上限导致无工具调用（截断后提示其直接调用工具，输出上限提高到 8192）。
- 用量：125 次请求，约 55 万输入 / 9 万输出 token，均在免费层内。

### 评测集 v1 与消融实验

40 个合成批次、4 个供应商/版式族，按族划分 dev 20 / val 8 / test 12（test 族在开发中未出现）。
B0 单次模型 4/36、B1 加目录与规则 9/36（另有 3 次关键漏错）、B2 固定工作流 12/12、B3 自适应 Agent 12/12（test，澄清前）。
完整报告、方法与局限见 [docs/experiments/ablation-v1.md](docs/experiments/ablation-v1.md)。

```bash
services/api/.venv/bin/python evals/graders/grade.py --set v1 --split dev
```

重新生成样例：

```bash
services/api/.venv/bin/python scripts/generate_samples.py
```

## 当前限制

- 组织内没有更细的角色权限（管理员和成员权限相同），没有邀请成员的界面（可用命令行在已有组织里建号）。
- 检索是 BM25 风格关键词检索，未使用向量库（PostgreSQL 镜像已带 pgvector，尚未使用）。
- 解析器只针对清晰的数字 PDF、扫描件、标准表头的 XLSX 和清晰图片验证过；表头不标准或多页表格的布局尚未覆盖。
- 单一币种（AUD），不计算税费、折扣、运费（规则包未声明）。
- 两个模型适配器的请求格式、工具调度、错误参数、限流/额度回退和服务端约束由脚本化假客户端测试覆盖
  （`tests/test_claude_loop.py`、`tests/test_nvidia_loop.py`）；Claude 尚未用真实 key 跑过评测。
- 多个 API 进程同时为同一案件发起运行时，"同一案件只有一个运行"的检查只在单个 API 进程内可靠。
