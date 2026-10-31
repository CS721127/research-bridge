# RecordBridge

基于证据的多文档业务处理 Agent。首个场景：报价单（PDF）、采购单（XLSX）和送货单（图片）之间的采购核对。
完整立项计划见 [docs/plan.md](docs/plan.md)。

**当前状态：v0.1 集成演示（本地运行）。** 一条完整流程可以重跑：导入材料 → 解析并保留来源 → 调查 → 人工澄清 →
重新核对 → 批准指定版本 → 导出并验证。以下指标只来自 8 个合成开发批次，不是测试集结果。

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

打开 http://localhost:5173 ，从样例批次导入一个案件，点击“开始核对”。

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
- **轨迹与恢复**：每次工具调用、模型轮次、状态转换都有记录；服务重启后中断的运行可从检查点恢复（已解析材料不重解析、不重复建记录）。

## 目录

```
apps/web/              React + TypeScript + Vite 工作区
services/api/app/      FastAPI 服务
  parsing/             pdf.py, xlsx.py, image.py（Tesseract）, table.py（共用表格重建）
  reconcile.py         确定性核对引擎
  services.py          案件、版本、事实、结果版本、澄清、批准
  agent/               tools.py（工具与服务端约束）, runner.py（编排/规则工作流）, llm.py（Claude 循环与视觉解析）
  exporter.py          导出与 verify_delivery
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

重新生成样例：

```bash
services/api/.venv/bin/python scripts/generate_samples.py
```

## v0.1 的限制

- 单组织、无登录；`organizations` 表和事实过滤已就位，多用户隔离属于 v0.2。
- SQLite + 进程内后台线程；接口按 SQLAlchemy 写，可换 PostgreSQL，独立 worker/队列尚未实现。
- 检索是 BM25 风格关键词检索，未使用向量库。
- 解析器只针对清晰的数字 PDF、标准表头的 XLSX 和清晰图片验证过；扫描 PDF 需要配置 Claude 视觉解析。
- 单一币种（AUD），不计算税费、折扣、运费（规则包未声明）。
- 两个模型适配器的请求格式、工具调度、错误参数、限流/额度回退和服务端约束由脚本化假客户端测试覆盖
  （`tests/test_claude_loop.py`、`tests/test_nvidia_loop.py`）；真实模型的调查质量需要用 key 跑评测才能知道。
- 无文本层的扫描 PDF 在规则模式下报告为解析失败（需要补材料）；有 key 时可用视觉模型重新解析。
