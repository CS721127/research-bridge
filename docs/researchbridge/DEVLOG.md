# ResearchBridge 研发记录

## 2026-11-03 · Phase 0 审查与 Phase 1 最小纵向切片

### 做了什么

- Phase 0：审查 RecordBridge 全部模块，输出 `MIGRATION_AUDIT.md`（reuse / adapt / replace / defer）。
  打本地标签 `recordbridge-v0.2` 作为快照；旧代码（`services/api`、`apps/web`）保持不动。
- Phase 1：新建 `researchbridge/` 包，实现一条“报告主张 → 运行 → 证据 → 发现 → 报告”的确定性链路，
  命令行入口 `python -m researchbridge`。不调用任何外部模型；研究目录只读。
- 从旧代码沿用的思路（重写而非 import）：内容哈希、确定性判定、未知不等于通过、结论必须带证据、
  输入指纹绑定结果、人工裁定记录、报告回读验证、工具执行轨迹。

### 实际执行的命令与结果

```bash
services/api/.venv/bin/python -m pytest researchbridge/tests -q   # 14 passed
services/api/.venv/bin/python -m researchbridge check ~/Documents/tmp/9444/epoch_search_without_weights/epoch_search
```

真实目录（NCBI Disease / Qwen3 五轮实验，不含权重的打包版）：356 个文件，19 个运行（15 个评估、4 个训练），
从 `README.md`、`最终汇总.md`、`逐轮验证报告.md` 抽取 145 条主张，生成 150 条发现：
已验证 147、证据不足 3、存在冲突 0、尚未检查 0；同样输入重复运行，报告逐字节相同。

值得记录的发现（均来自工具结果，见 `var/researchbridge/epoch_search-*/report.md`）：

1. 报告中的 P/R/F1、TP/FP/FN、JSON 失败数与对应评估目录的 `metrics.json` 一致，且可由 `predictions.jsonl`
   的逐篇计数重算得到；三个比例的最佳轮次按记录的规则（最高 F1、同分取较早）重新选择后与报告一致。
   这说明报告与开发集评估记录一致，**不代表结果已被复现**，也不涉及 test。
2. README 第 7 行写“每轮权重及优化器在 checkpoint 目录”，本目录 15 个 checkpoint 都没有权重和优化器文件
   （本目录是 without_weights 打包版）。最终汇总第 13 行“模型检查点均保留”同理只能部分支持。记为证据不足。
3. 10 个评估运行的 `config.json` 中 `fraction=0.1` 与 `training_fraction`（0.25/0.5）不同；目录名与
   `training_fraction` 一致，因此按后者判断。字段含义需要确认（报告中列为“需要你确认”）。
4. `status.json`、`best_models.json`、`all_epoch_results.json` 里的运行路径是另一台 Windows 机器的绝对路径，
   工具按目录名对应；逐项数值与原始运行完全一致，引用的 checkpoint 步数与轮次对应。

### 开发中发现并修正的问题

- 抽取：README 中“停止并保留证据”被误识别为“文件保留”主张；真正的位置声明（“每轮权重及优化器：路径”）
  一开始没有抽到。增加“项目：路径模式”规则，并排除“保留证据”。
- 判定过宽：checkpoint 目录存在就判为“检查点已保留”。改为同时要求权重文件存在。
- Windows 路径识别的正则多写了一个反斜杠，导致从未触发；由测试发现并修复。

### 尚未实现 / 已知限制

- 主张抽取只覆盖表格和少量固定句式；其他陈述不会被检查（报告中会列为“尚未检查”）。
- 运行身份识别依赖目录命名（`train_050`、`eval_050_epoch_5`）和 `config.json` 字段；其他项目结构需要新规则或 `claims.json`。
- 不支持图像证据、论文 PDF 结构解析、OCR（Phase 3）；不运行任何脚本，“重算”只基于已保存的逐篇计数。
- 只看单个目录：本目录外单独保存的权重（如同级的 `qwen_*pct_epoch_*`）不会被发现，除非扫描上一级目录。
- 状态存储用 JSON 文件，没有 SQLite 索引；没有 Web 界面。

### 下一步（最小任务）

1. 扫描上一级目录 `~/Documents/tmp/9444`，让“权重已单独保存”的主张能被核实。
2. 用户确认 `fraction` 字段含义后，用 `decide --ack` 记录。
3. 在 Regional Style Transfer 项目上试运行 `scan`，记录哪些结构无法识别，作为规则扩展的依据。
4. Phase 2 前，建立人工标注的小型案例集（字段抽取、匹配、冲突 P/R、错误肯定率），作为 Agent 对照的基线。

## 2026-11-03（续）· Phase 1 加固：多包目录、权重哈希、哈希清单、第二个项目诊断

### 做了什么

- **从上一级目录扫描**：`check ~/Documents/tmp/9444` 现在能自动找到报告（项目根目录及直接包含运行目录的文件夹中的 .md），
  报告里的相对路径模式按报告所在目录解析，汇总文件中的运行按目录名对应。
- **选定权重核对**：识别记录了 `checkpoint` 与 `weight_sha256` 的文件（如 `selection_info.json`），按需计算权重文件哈希，
  并关联到训练检查点和该轮评估的 F1；同名 zip 只比较成员名和大小。哈希先于主张检查计算，
  “检查点均保留”类主张会计入单独保存且哈希一致的权重。
- **打包说明**：权重/优化器缺失时，引用包内说明文件中“已排除”的原句作为证据。
- **哈希清单**：支持 JSON 清单（路径 + sha256）和 `sha256sum` 格式文本清单；条目按清单目录或项目根目录解析。
  不带日期的清单出现不一致记为冲突；带日期或 release 标记的清单视为快照，不一致记为证据不足（当前文件已不是那个版本）。
- 忽略 `.DS_Store` 等系统文件；默认不从 AGENTS / CLAUDE / CODEX / *TASK* 等说明文件抽取主张；
  “保留”类主张要求列出至少两类产物或写明“均/都保留”。

### 实际执行的命令与结果

```bash
services/api/.venv/bin/python -m pytest researchbridge/tests -q          # 19 passed
services/api/.venv/bin/python -m pytest services/api/tests -q            # 42 passed（旧代码未改动）
services/api/.venv/bin/python -m researchbridge check ~/Documents/tmp/9444
services/api/.venv/bin/python -m researchbridge check ~/Documents/project C
```

- NER 上一级目录：已验证 150、证据不足 3、冲突 0；718 次工具调用（358 次哈希）；重复运行报告逐字节相同。
  三个选定适配器的权重哈希与 `selection_info.json` 一致，并对应到训练检查点和该轮 dev F1；
  `file_manifest.json` 列出的 355 个文件哈希全部一致。README 第 7 行“每轮权重及优化器”仍为证据不足：
  15 个检查点中只有 3 个（各比例最佳轮次）的权重被单独保存，打包说明写明其余权重与优化器被排除。
- Regional Style Transfer（诊断性运行，未做针对性规则）：1,198 个文件，**0 个运行被识别**。
  得到的发现全部来自 6 个哈希清单：`records/FILE_SHA256.txt` 中 6 个文件（如 README.md、decision_log.jsonl）在记录后被修改（冲突）；
  4 个带日期的发布/修复清单中部分文件已不是快照版本；数据集清单的 42 个文件不在本目录（数据可能在 Colab 或其他位置）。
  README 状态表中的研究主张（GPU 输出 32/32 哈希一致、单评者盲评、P2 未执行等）被列为“尚未检查”。

### 从第二个项目得到的结论

- 运行识别目前依赖 NER 项目的约定（`config.json` / `metrics.json` / `train_*` / `eval_*`），对生成类项目无效：
  Style Transfer 的证据是图像、逐图 `.png.json` 元数据、盲评目录（R1/R2/R3）、审计和决策日志。
- 只有示例文件使用 `run_id + status: planned` 格式，没有真实运行清单，因此暂不实现基于清单的运行识别（避免过度设计）。
- 这些属于转型文档的 Phase 3（多模态与视觉证据），在 Phase 2 之后处理。

### 下一步

1. （等待用户）确认 NER 评估配置中 `fraction` 字段的含义，用 `decide --ack F154 --note ...` 记录。
2. 建立人工标注的小型案例集，作为 Phase 2 Agent 与规则基线对照的评测（字段抽取、运行匹配、冲突 P/R、错误肯定率）。
3. Phase 2：在确定性工具之上加入有边界的调查 Agent（复用旧的模型适配器与用量保护），先从“主张无法自动关联运行时提出候选与问题”做起。

## 2026-11-03（续）· 稳定键与人工裁定

- 问题：裁定原来按位置编号（C012、F154）保存。同一发现在实验目录与上一级目录扫描中编号不同（F150 / F154），
  报告新增一行后编号也会整体移动，旧裁定会落到错误的条目上。
- 改为内容派生的稳定键：主张键 = 类型 + 文件 + 原句 + 指标 + 上下文；发现键 = 检查类型 + 主张键（或项目级检查的对象）。
  `decide` 仍接受可见编号，内部换算为稳定键保存；新增回归测试：在报告前插入一行后，裁定仍作用于同一主张。
- 人工裁定可附带 `--status`。改动会写进该发现的事实（“状态由 A 改为 B，依据人工裁定”）和报告的“人工裁定”一节，不会静默生效。
- 已记录用户确认：NER 评估配置中的 `fraction=0.1` 是 `--fraction` 的默认值经 `vars(args)` 写入，评估不使用；
  依据为 `code/epoch_runner.py` 第 265、266、311 行与 `code/epoch_workflow.py` 第 134 行。两个扫描范围中该项均为“已验证（人工裁定）”。
- 结果：实验目录 已验证 147 / 证据不足 2；上一级目录 已验证 151 / 证据不足 2；冲突 0，无待确认项。测试 20 个通过。
- 用户说明：9444 是测试数据，可以修改；Regional Style Transfer 不得修改；下一步用 project A（已完成但结论失败的研究）作为新的测试对象。
