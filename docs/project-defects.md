# PopiPaper 项目缺陷清单

审查对象：`D:\pyprojects\search-papers`

审查时间：2026-06-19

## 结论

旧项目已经具备可用的文献搜索、摘要补全、LLM 评审、DOI/OpenAlex、Zotero 本地导入和阅读工作区能力，但它更像一个“不断叠加任务脚本的研究工作台”，而不是一个容易复用的产品化工具。主要问题不是缺能力，而是入口、状态、目录、任务边界和失败恢复没有被统一抽象。

## 缺陷清单

### 1. CLI 入口过重，命令职责混杂

- [ ] `src/popipaper/cli.py` 约 533 行，把 DBLP 抓取、LLM 分析、PaperCopilot 解析、PDF 翻译、DOI 解析、Zotero 导入、阅读工作区初始化全部放在一个文件里。
- [ ] CLI 直接承载大量业务分支，命令参数和流程逻辑混在一起，后续新增“引用图谱”“主题拼图”“Zotero 导出兜底”等能力时会继续膨胀。
- [ ] 命令命名以单点工具为主，例如 `analyze`、`zotero-import-csv`，缺少高层研究工作流入口，例如 `workflow citation-puzzle`。
- [ ] 用户需要知道很多中间文件路径和参数组合，文档里也需要用长命令解释如何绕过默认行为，说明 CLI 抽象不够贴近真实任务。

### 2. 工作流状态散落在临时目录

- [ ] 大量真实任务脚本和结果堆在 `data/paper_search/tmp/`，例如 `run_foundation_llm_review.py`、`run_feature_crossing_recommend_review.py`、多轮 scored/final/summary CSV。
- [ ] 临时脚本虽然实用，但输入、输出、prompt、字段、重试策略多为任务内硬编码，复用时需要复制再改。
- [ ] 旧项目没有“每次研究运行一个 workspace”的统一状态模型，导致一次调研的 raw、candidate、score、zotero、report 分散在多个目录。
- [ ] 断点续跑能力存在于个别脚本中，但没有成为通用库能力；`pipelines/analysis.py` 仍是串行循环，失败状态只靠控制台输出。

### 3. 数据模型不统一

- [ ] 不同模块使用不同字段名：`Title`/`title`、`Abstract`/`abstract`、`Venue`/`venue`、`paper_uid`/`source_id` 等混用。
- [ ] `PaperRecord` 能覆盖导入 Zotero，但 citation graph、screening score、relationship、workspace path 等研究状态没有统一模型。
- [ ] CSV 是主要交换格式，但缺少 schema/version 标记，历史 CSV 字段变化后很难自动兼容。
- [ ] PaperCopilot、DBLP、Semantic Scholar、OpenAlex、arXiv 的元数据没有统一合并策略和置信度记录。

### 4. 论文源接入能力偏窄

- [ ] `integrations/semantic_scholar.py` 目前只按标题补摘要，没有封装 Semantic Scholar Graph API 的 paper detail、references、citations、pagination、rate limit 状态。
- [ ] `integrations/openalex.py` 能解析 DOI 和标题搜索，但没有成为 citation expansion 的候选源或 fallback graph source。
- [ ] HyFormer 这类最新 arXiv 论文可能引用记录不完整，旧项目没有“API 找不到时记录限制并降级到人工种子/主题种子”的机制。
- [ ] 没有缓存层；重复请求 Semantic Scholar/OpenAlex/arXiv 时会浪费额度，也不便于审计。

### 5. LLM 评审能力可用但未产品化

- [ ] `pipelines/analysis.py` 的 LLM 评审是单线程串行，适合小样本，不适合几百篇以上候选。
- [ ] 并发、重试、跳过已完成、分块 append、错误字段这些能力只存在于 `data/paper_search/tmp/run_*.py` 任务脚本中。
- [ ] LLM 输出 JSON schema 没有集中管理；每个 prompt/脚本自己定义字段，后续报告和筛选很难通用。
- [ ] 失败时默认返回低分结果，容易把 API 错误混入“论文不相关”，缺少独立错误队列。

### 6. Zotero 导入边界不清晰

- [ ] `zotero-import-csv` 默认过滤条件仍绑定旧的“表征学习 insight_score>=9 + foundation_relevance_score==5 + representation + 排除 ICLR 2026”任务。
- [ ] 当前导入依赖 Zotero 桌面端和本地 Connector；当 Zotero 不可用时，旧项目没有统一导出 RIS/BibTeX/CSV 兜底。
- [ ] Zotero duplicate check 主要按标题精确匹配，缺少 DOI/arXiv/S2/OpenAlex ID 辅助去重。
- [ ] 批量导入结果 CSV 有状态记录，但没有和更大的研究 workspace、报告、阅读计划连接起来。

### 7. 阅读协议和搜索流程没有闭环

- [ ] `docs/论文阅读协议.md` 设计了管理 Agent/子 Agent、index、state、notes/single、synthesis，但旧搜索工作流没有直接产出符合该协议的 workspace。
- [ ] `reading_pipeline.py` 主要从 Zotero RDF export 初始化阅读空间，而不是从搜索/筛选/citation graph 结果直接初始化。
- [ ] 论文“纳入 Zotero”和“纳入阅读计划”是两个割裂动作，用户需要手工在 Zotero export 和项目 notes 之间切换。
- [ ] 对“主题拼图”这种多跳引用梳理任务，旧项目没有明确的 graph、edge、cluster、evidence、report artifact。

### 8. 用户体验依赖经验而非系统引导

- [ ] 新手需要先理解 DBLP、PaperCopilot、Semantic Scholar、OpenAlex、Zotero、本地 prompt、临时 CSV 等多个概念，路径选择成本高。
- [ ] 文档质量不错，但文档承担了太多“告诉用户如何绕开系统缺口”的职责。
- [ ] 没有 `workspace init`、`workspace status`、`workflow run` 这样的高层命令帮助用户知道当前任务进度。
- [ ] 报告生成不是一等能力，更多依赖人工从 scored CSV 中总结。

### 9. 可测试性和可维护性不足

- [ ] 旧项目没有系统化测试覆盖核心边界：CSV schema、citation expansion、LLM JSON parsing、Zotero fallback、report generation。
- [ ] 外部服务调用分散，mock 难度较高。
- [ ] 配置读取以全局项目根为核心，不适合把多个独立研究 workspace 并行管理。
- [ ] 失败恢复标准不统一，有的流程支持跳过完成项，有的流程只能重跑。

## 新架构必须解决的问题

- [ ] 用 workspace 作为一次研究运行的唯一状态根目录。
- [ ] 把 CLI 拆成高层命令和低层模块，避免继续堆单文件入口。
- [ ] 把 Paper、CitationEdge、ScreeningDecision、WorkspaceState、ZoteroArtifact 建成统一模型。
- [ ] citation expansion 必须支持缓存、深度、limit、失败记录和 API 限制说明。
- [ ] Zotero 必须支持“本地同步优先，RIS/BibTeX/CSV 导出兜底”。
- [ ] LLM 评审必须支持 JSON schema、重试、错误字段、可断点续跑。
- [ ] 报告生成必须成为一等输出，能从 workspace 状态直接生成验收文档。
- [ ] HyFormer 验收工作流必须从 seed 论文出发，产出 citation graph、筛选结果、Zotero-ready artifacts 和最终主题报告。
