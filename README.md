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

### Claude（可选）

在 `.env` 里填入 `ANTHROPIC_API_KEY` 后，调查阶段由 Claude（默认 `claude-opus-5-5`）驱动：它通过工具读取证据、检索规则和目录、
为每个未决问题撰写澄清问题、写总结和供应商沟通草稿，并可在 OCR 可疑时用视觉模型重新解析。没有 key 时使用固定顺序的规则工作流。
请求启用了服务端 refusal fallback（`fallbacks: "default"`）。

两种模式下，结论都由确定性的 [reconcile.py](services/api/app/reconcile.py) 在最后重新计算：模型可以影响调查过程，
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
`experiments/results/`。加 `--mode claude` 用 Claude 跑同一批次（会产生 API 费用）。

当前（规则工作流，8 个合成开发批次）：8/8 批次成功，差异 precision 1.0 / recall 1.0，关键漏错 0，包括修订版送货单后的重新核对。
批次覆盖：完全一致、单价差异、部分交付与修订版、箱规未知、金额错误、公式无缓存、模糊品名、计划外商品、文档伪指令、
重复行、超量送货、漏送、未报价、SKU 与品名冲突、引用旧单号、无文本层扫描件。
样本很小、与开发同源（批次和标准答案由同一人设计），不能外推。生成脚本输出逐字节可复现。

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
- Claude 模式的请求格式、工具调度、并行结果、拒答回退和服务端约束由脚本化假客户端测试覆盖（`tests/test_claude_loop.py`），
  但尚未用真实 key 跑过评测，模型的实际调查质量未知。
- 无文本层的扫描 PDF 在规则模式下报告为解析失败（需要补材料）；有 key 时可用视觉模型重新解析。
