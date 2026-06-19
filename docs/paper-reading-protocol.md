# PopiPaper 论文阅读协议

本文档迁移自旧项目的 `docs/论文阅读协议.md`，并按 PopiPaper v0 的 workspace-first 架构做了收敛。旧协议的核心原则保留：**管理 Agent 管流程，不直接读论文正文；子 Agent 在干净上下文中读单篇论文；所有长期状态必须落盘。**

## 1. 为什么需要这个协议

PopiPaper 的搜索工作流能产出 citation graph、screening score、Zotero 条目和 PDF，但这些还不是“读过论文”。从搜索到综述之间还缺一层可追踪阅读流程：

1. 从候选池中挑选本轮要读的论文。
2. 为每篇论文生成单独的阅读任务。
3. 子 Agent 只拿到必要上下文和指定论文材料。
4. 子 Agent 输出结构化阅读结果。
5. 管理 Agent 审查结果、压缩摘要、更新主题图谱。

这个协议的目标是避免把“搜索结果”“摘要判断”“全文阅读结论”混在一起。

## 2. Workspace 目录

每个研究 workspace 下增加 `reading/`：

```text
workspaces/<workspace>/
  reading/
    index.csv                 # 阅读状态真源
    state.md                  # 当前阅读恢复文件
    notes/
      single/                 # 单篇长笔记，保存子 Agent 完整输出
      summaries/              # 单篇压缩摘要
    agent_tasks/              # 每篇论文的子 Agent 任务包
    synthesis/
      literature-map.md       # 已读论文才能进入的主题图谱
      method-comparison.md    # 方法对比
      experiment-map.md       # 数据集/指标/baseline 对照
```

`reading/index.csv` 是阅读状态真源；`state.md` 是恢复上下文的入口；`agent_tasks/` 是派发给干净上下文子 Agent 的任务包。

## 3. 角色边界

### 3.1 管理 Agent

管理 Agent 负责：

- 根据用户研究目标创建阅读计划。
- 维护 `reading/index.csv`、`state.md` 和 synthesis 文件。
- 为每篇论文生成清晰的子 Agent 任务包。
- 接收子 Agent 输出并归档到 `notes/single/`。
- 审查子 Agent 输出是否区分事实、作者主张、实验支持和判断。
- 只基于已归档的子 Agent 输出做跨论文综合。

管理 Agent 禁止：

- 直接阅读 PDF 全文、HTML 全文或附录全文并写成结论。
- 把筛选摘要或自己猜测当作全文阅读结论。
- 把主线程完整上下文交给子 Agent。
- 派发“读一下这篇论文”这种模糊任务。
- 混合不同论文结论但不标明来源。

管理 Agent 可以读取：

- 标题、作者、年份、venue、摘要、DOI、arXiv、S2/OpenAlex ID。
- citation graph、screening score、Zotero/PDF 状态。
- 用户已经给出的备注、目标和优先级。
- 子 Agent 已经归档的阅读结果。

### 3.2 子 Agent

子 Agent 负责：

- 在干净上下文中阅读单篇论文。
- 按任务包回答具体问题。
- 使用中文输出，关键术语保留英文。
- 区分论文事实、作者主张、实验支持、推断和子 Agent 判断。
- 把不确定信息标出来，不编造。

子 Agent 禁止：

- 使用主线程中未显式提供的上下文。
- 擅自扩大到多篇综述，除非任务包要求对比。
- 用常识背景替代论文证据。
- 把“可能适用”写成“肯定适用”。

## 4. 阅读队列生成

推荐从 workspace screening 结果生成阅读队列：

```powershell
uv run popipaper reading plan hyformer-unified-modeling --min-score 4 --limit 12
```

默认排序：

1. screening score 从高到低。
2. category 优先级：`unified architecture`、`feature-sequence fusion`、`feature interaction`、`sequence modeling`、`scaling`、`background`。
3. 标题字母序。

推荐优先级：

- `MUST_READ`: score = 5
- `HIGH`: score = 4
- `BACKGROUND`: score = 3

状态集：

```text
TODO
ASSIGNED
READING
READ
REVIEWED
SUMMARIZED
SYNTHESIZED
SKIPPED
BLOCKED
```

## 5. 子 Agent 任务包

每篇论文会生成：

```text
reading/agent_tasks/<safe_paper_id>.md
```

任务包必须包含：

- 用户画像。
- 本次阅读目标。
- 论文元数据。
- PDF/Zotero 状态。
- 信息目标。
- 输出模板。
- 禁止事项。
- 停止条件。

子 Agent 使用任务包时，默认：

```text
fork_context: false
```

## 6. 单篇论文输出模板

子 Agent 应按以下结构输出，并由管理 Agent 保存到 `reading/notes/single/<safe_paper_id>.md`：

```text
# 单篇论文阅读结果

## 1. 元信息
- 标题：
- 作者：
- 年份：
- 来源：
- 链接或文件：

## 2. 一句话贡献

## 3. 问题定义
- 论文要解决的问题：
- 输入：
- 输出：
- 任务设定：
- 与用户研究方向的关系：

## 4. 方法拆解
- 总体思路：
- 关键模块：
- 模块之间的数据流：
- 训练目标或优化目标：
- 推理流程：
- 关键假设：

## 5. 实验设计
- 数据集：
- 评价指标：
- baseline：
- 主实验结论：
- 消融实验：
- 其他重要实验：

## 6. 证据强度
- 哪些结论被实验直接支持：
- 哪些结论只是作者主张：
- 哪些结论证据不足：

## 7. 局限性
- 作者承认的局限：
- 子 Agent 发现的潜在局限：
- 对用户项目的风险：

## 8. 对用户项目的价值
- 可直接复用：
- 可间接借鉴：
- 不建议采用：
- 适配条件：

## 9. 复现与实现判断
- 是否值得复现：
- 复现难点：
- 所需数据：
- 所需模型或依赖：
- 预估实现风险：

## 10. 综述价值
- 是否适合作为关键论文：
- 可放入哪个主题：
- 应与哪些论文比较：
- 可引用的论点：

## 11. 待核查问题

## 12. 可信度评分
- 阅读完整度：
- 结论可信度：
- 与用户目标相关度：
- 推荐后续动作：
```

## 7. 针对 HyFormer 统一建模方向的默认信息目标

对于 `hyformer-unified-modeling` workspace，子 Agent 默认关注：

1. 论文是否同时涉及非序列特征交叉和序列/行为建模。
2. 它是前置谱系、同波工作，还是 HyFormer 后续扩展。
3. 模型里特征交互发生在什么阶段：输入 token 化、早期 cross、Transformer 内部、late fusion、loss/serving 侧。
4. 是否只是简单 concat，还是有显式机制让 non-sequential feature 和 sequence feature 交互。
5. 对多场景推荐的可迁移点：场景 token、SID/语义 ID、用户行为 token、dense/sparse field 的统一表达。
6. 实验是否能证明统一建模优于分别编码再拼接。
7. 如果要借鉴到用户自己的研究，最大工程风险和论文风险是什么。

## 8. 质量控制

管理 Agent 审查单篇输出时看以下问题：

- 是否完整回答任务包的信息目标。
- 方法描述是否精确到输入、模块、数据流、loss、推理。
- 实验结论是否说明数据集、指标和 baseline。
- 是否区分作者主张和实验支持。
- 是否指出局限性和适配条件。
- 是否把与用户项目相关的价值讲清楚。
- 是否存在无证据推断。

不合格时：

- 要求子 Agent 补充。
- 派发审查型子 Agent。
- 标记 `BLOCKED` 并说明缺材料。
- 不把该论文纳入 synthesis。

## 9. 阶段性综合

只有当论文进入 `READ` 或更高状态后，才能被写入：

- `synthesis/literature-map.md`
- `synthesis/method-comparison.md`
- `synthesis/experiment-map.md`

综合时必须标明来源论文，不得把筛选阶段的摘要判断写成全文结论。

## 10. 与 Zotero/PDF 的关系

Zotero/PDF 是阅读材料入口，不等同于阅读状态。

`reading/index.csv` 会记录：

- `zotero_item_key`
- `pdf_child_count`
- `pdf_url`

如果 `pdf_child_count = 0`，该论文可以进入队列，但状态应保持 `BLOCKED` 或 `TODO`，任务包中必须提示“需要补 PDF 或改读网页/arXiv”。

## 11. 当前完善点

相对旧协议，新协议增加了：

- 与 PopiPaper workspace 目录绑定。
- 从 screening score 自动生成阅读队列。
- 每篇论文生成独立子 Agent 任务包。
- 记录 Zotero/PDF 状态，避免派发无法访问的论文。
- 明确 HyFormer/统一建模方向的信息目标。
- 强制区分“搜索筛选判断”和“全文阅读结论”。
