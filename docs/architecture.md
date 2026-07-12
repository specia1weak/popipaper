# PopiPaper v0 新架构设计

## 设计目标

新项目目标不是重写旧项目的所有能力，而是把最常用、最容易出错的文献调研路径产品化：

1. 从一篇或一组 seed paper 出发。
2. 解析论文元数据。
3. 沿引用/被引用关系扩展 citation graph。
4. 用规则和 LLM 对候选论文做结构化筛选。
5. 生成 Zotero 可同步或可导入的文件。
6. 生成可验收、可继续阅读的主题报告。

核心改动：**每一次研究调研都是一个 workspace**。所有 raw metadata、graph、screening、Zotero artifact、report 都落在同一个 workspace 下，避免旧项目中 `data/paper_search/tmp/` 继续堆一次性脚本和 CSV。

## 目录结构

```text
D:\pyprojects\popipaper\
  pyproject.toml
  README.md
  data/
    papercopilot/
      *.json
  docs/
    project-defects.md
    architecture.md
    papercopilot-data-source.md
    paper-reading-protocol.md
    zotero-pdf-attachment.md
  prompts/
    unified_modeling_screen.md
  src/
    popipaper/
      __init__.py
      __main__.py
      cli/
        __init__.py
        main.py
        research.py
      core/
        __init__.py
        config.py
        models.py
        workspace.py
        jsonio.py
      sources/
        __init__.py
        base.py
        catalog.py
        coordinator.py
        targets.py
        papercopilot.py
        dblp.py
        semantic_scholar.py
        enrichment.py
        openalex.py
        arxiv.py
      llm/
        __init__.py
        client.py
        screen.py
      literature/
        __init__.py
        search_pipeline.py
        quickscan_report.py
        citation_graph.py
        puzzle.py
        report.py
      zotero/
        __init__.py
        client.py
        export.py
  workspaces/
    hyformer-unified-modeling/
      workspace.json
      state/
        paper_meta.jsonl
        source_plan.json
        search_runs.jsonl
        enrichment_runs.jsonl
        seed.json
        papers.jsonl
        edges.jsonl
        screening.jsonl
        run_log.md
      raw/
        semantic_scholar/
        openalex/
        arxiv/
      candidates/
        search_results.csv
        citation_candidates.csv
        screened_papers.csv
      zotero/
        hyformer_unified_modeling.ris
        hyformer_unified_modeling.bib
        hyformer_unified_modeling.csv
        zotero_sync_results.json
      papers/
        pdfs/
        paper_files.csv
        missing_pdfs.csv
        pdf_copy_summary.json
        pdf_copy_errors.json
      reports/
        hyformer_unified_modeling_report.md
      reading/
        index.csv
        state.md
        agent_tasks/
        notes/
          single/
          summaries/
        synthesis/
```

## CLI 表面

### 文献快检

```powershell
uv run popipaper sources list
uv run popipaper sources coverage --venue ICLR --year 2025
uv run popipaper search map --venue ICLR --year 2025 --query recommendation
uv run popipaper enrich map
uv run popipaper quickscan map --venue ICLR --year 2025 --query recommendation --topic "recommendation systems"
uv run popipaper fetch map --min-score 3
```

职责：

- 所有搜索源实现统一的 `SearchSource.search(SearchRequest) -> SearchResult` 协议，并输出 `PaperMeta`。
- 指定会议/年份时，PaperCopilot 本地数据存在即成为该 scope 的第一召回源；缺失 scope 才进入 DBLP。
- DBLP 提供计算机领域会议书目候选，不提供摘要；Semantic Scholar 只补摘要缺失的记录。
- OpenAlex 负责无法确认完整性的在线兜底和 OA 地址，arXiv 负责预印本元数据与直接 PDF。
- 搜索、补全和筛选均持久化，可重复运行；Zotero 写入与 PDF 下载必须显式启用。

完整的匹配阈值、覆盖语义和 workspace 文件说明见
[`docs/search-and-quickscan.md`](search-and-quickscan.md)。

### Target-driven planning

第二阶段将研究意图拆成 `ResearchObjective`、`SearchTarget`、`SearchPolicy`
和 `ScreeningTarget`。每个 source 先产生 `SourceSearchPlan`，再执行计划；
筛选 target 则由规则筛选器或版本化 LLM prompt renderer 执行。

```powershell
uv run popipaper plan demo --query "generative recommendation" --source arxiv
uv run popipaper target show demo
uv run popipaper target apply demo --file docs/target-bundle.example.json
```

详细协议、arXiv 查询编译和 JSON bundle 示例见
[`docs/target-driven-search.md`](target-driven-search.md)。

### 诊断

```powershell
uv run popipaper doctor
```

输出：

- 项目根目录和 workspace 根目录。
- `.env` 加载路径。
- LLM 配置是否存在。
- Semantic Scholar key 是否存在。
- Zotero 本地接口是否可用。

### Workspace

```powershell
uv run popipaper workspace init hyformer-unified-modeling
uv run popipaper workspace status hyformer-unified-modeling
```

职责：

- 创建标准目录。
- 写入 `workspace.json`。
- 从 state 文件统计 paper、edge、screening、report 状态。

### Seed 解析

```powershell
uv run popipaper seed resolve hyformer-unified-modeling `
  --title "HyFormer: Revisiting the Roles of Sequence Modeling and Feature Interaction in CTR Prediction"
```

职责：

- 使用 Semantic Scholar、arXiv、OpenAlex 解析 seed。
- 写入 `state/seed.json`。
- 写入或更新 `state/papers.jsonl`。

### Citation graph 扩展

```powershell
uv run popipaper citations expand hyformer-unified-modeling --depth 2 --max-first-hop 40 --max-second-hop-per-paper 8
```

职责：

- 第一跳：查找引用 seed 的论文。
- 第二跳：查找引用第一跳论文的论文。
- 保留 edge：`source_paper_id -> citing_paper_id`。
- 缓存 API 原始响应。
- 记录失败、限流、空结果和降级原因。

### Screening

```powershell
uv run popipaper screen hyformer-unified-modeling --topic unified-modeling --use-llm
```

职责：

- 先用规则分层筛选候选。
- 可选调用 LLM 输出结构化判断。
- 输出 `screening.jsonl` 和 `screened_papers.csv`。
- 错误和“不确定”不能混入低分，必须单独记录。

### PaperCopilot

```powershell
uv run popipaper papercopilot list
uv run popipaper papercopilot import feature-cross-recommend-2025-2026 --dataset iclr2026 --dataset icml2025 --dataset nips2025 --keyword recommend
```

职责：

- 从 `data/papercopilot/*.json` 或旧项目 fallback 路径读取离线会场数据。
- 按 dataset、关键词和接收状态导入 workspace。
- 作为会场级候选池，补足 API 搜索在最新会议和关键词召回上的不稳定性。
- 保留来源字段 `source=papercopilot` 和 `discovered_by=papercopilot:{dataset}`，避免和 citation graph 结果混淆。

### Zotero

```powershell
uv run popipaper zotero export hyformer-unified-modeling
uv run popipaper zotero sync hyformer-unified-modeling
```

职责：

- `export` 永远可用，生成 RIS/BibTeX/CSV。
- `sync` 尝试使用 Zotero Local API / Connector。
- Zotero 不可用时不阻断 workflow，只写入 `zotero_sync_results.json`，并提示用户导入 RIS/BibTeX。

### Papers

```powershell
uv run popipaper papers materialize hyformer-unified-modeling --min-score 4
```

职责：

- 将筛选分数达到阈值的论文 PDF 物化到 workspace 本地目录。
- 优先复制 Zotero 已验证的 PDF 附件，覆盖 `pdf_url` 为空但 Zotero 中已有文件的情况。
- 如果 Zotero 不可用或条目没有 PDF，则回退到 `paper.pdf_url`、arXiv ID 或 arXiv DOI 推导出的 PDF URL。
- 输出 `papers/pdfs/`、`papers/paper_files.csv`、`papers/missing_pdfs.csv`、`papers/pdf_copy_summary.json` 和 `papers/pdf_copy_errors.json`。

常用选项：

- `--min-score 4`：只处理高相关论文。
- `--limit N`：只物化排序后的前 N 篇。
- `--output-dir <path>`：自定义 PDF 输出目录；相对路径按 workspace 解析。
- `--no-zotero`：跳过 Zotero 附件查找，只按 PDF URL 下载。
- `--no-download`：只复制 Zotero 附件，不做网络下载。
- `--force`：覆盖已存在的本地 PDF。

### Report

```powershell
uv run popipaper report hyformer-unified-modeling
```

职责：

- 汇总 seed、citation graph、筛选结果、关键论文族谱、方法拼图、Zotero artifact。
- 输出可作为验收成果的 Markdown 报告。

### Reading

```powershell
uv run popipaper reading plan hyformer-unified-modeling --min-score 4 --limit 12
uv run popipaper reading status hyformer-unified-modeling
```

职责：

- 从 workspace 的 screening 结果生成阅读队列。
- 创建 `reading/index.csv` 和 `reading/state.md`。
- 为每篇论文生成干净上下文子 Agent 任务包。
- 创建 `notes/single/` 与 `notes/summaries/` 模板。
- 记录 Zotero item key 和 PDF 子附件数量，避免派发无法访问的论文。

约束：

- 管理 Agent 只处理元数据、筛选结果、Zotero/PDF 状态和子 Agent 已归档输出。
- 管理 Agent 不直接阅读论文正文。
- 只有子 Agent 阅读并归档后的论文才能进入 `reading/synthesis/`。

### 一键验收工作流

```powershell
uv run popipaper workflow hyformer-puzzle
```

职责：

- 创建/恢复 `hyformer-unified-modeling` workspace。
- 解析 HyFormer。
- 扩展引用图谱。
- 筛选“非序列 + 序列特征统一建模”相关论文。
- 生成 Zotero-ready artifacts。
- 生成报告。

## 状态模型

### Paper

```text
paper_id
title
authors
year
venue
abstract
url
pdf_url
doi
arxiv_id
s2_id
openalex_id
source
citation_count
reference_count
fields_of_study
raw
```

### CitationEdge

```text
source_id
target_id
relation
hop
source_api
discovered_at
```

约定：

- `relation = cites` 表示 `source_id` 引用了 `target_id`。
- 对 HyFormer 验收，“引用 HyFormer 的论文”会记录为 `candidate_id cites hyformer_id`。

### ScreeningDecision

```text
paper_id
score
label
category
reason
evidence
matched_terms
decision_source
llm_error
created_at
```

评分含义：

- `5`：核心论文，直接讨论统一建模、融合架构、序列与非序列特征共同建模。
- `4`：强相关，讨论 feature interaction、user behavior sequence、ranking architecture 的关键模块。
- `3`：背景或谱系论文，可作为方法拼图节点。
- `2`：间接相关。
- `1`：不相关。
- `0`：无法判断或元数据不足。

## 外部服务策略

### PaperCopilot

优先用于：

- 按会议年份做粗筛。
- 批量寻找 `recommend`、`feature interaction`、`cross feature` 等候选论文。
- 在三大会、WWW/KDD/AAAI/ACL/EMNLP 等本地 JSON 数据集中建立候选池。

要求：

- 本地数据默认放在 `D:\pyprojects\popipaper\data\papercopilot\*.json`。
- 若新目录没有数据，则 fallback 到 `D:\pyprojects\search-papers\data\paper_search\papercopilot\*.json`。
- 大 JSON 不提交进 git。
- PaperCopilot 只负责候选召回，不负责完整 citation graph；引用关系、DOI、PDF 和引用数仍由 API source 补充。

### Semantic Scholar

优先用于：

- 标题解析。
- paper detail。
- citations。
- references。

要求：

- 支持 API key。
- 所有响应缓存到 `raw/semantic_scholar/`。
- 429/5xx 要记录在 run log 中。

### OpenAlex

用于：

- Semantic Scholar 解析失败时的标题搜索 fallback。
- DOI、venue、OA URL 补充。

### arXiv

用于：

- seed 是 arXiv URL/ID 时解析元数据。
- Semantic Scholar 还没有收录最新 arXiv 时兜底。

## LLM 筛选策略

默认先执行规则筛选，确保无 API key 时也能完成验收报告。LLM 只做“排序和解释增强”，不作为唯一真源。

但这只是默认省成本路径，不是架构限制。PopiPaper 允许“无粗筛、全量 LLM 评价”：当候选来自 PaperCopilot 这类结构化会场数据，且 DeepSeek API 成本、额度和吞吐足够时，查询覆盖和判断准确性优先于 token 节省。此时可以只按会议年份导入候选，或使用很宽的关键词，然后让 LLM 对全量候选输出结构化判断。

规则信号：

- 统一建模：`unified`, `one transformer`, `single transformer`, `joint modeling`, `feature interaction and sequence modeling`
- 非序列特征：`feature interaction`, `multi-field`, `cross feature`, `tabular`, `dense feature`, `sparse feature`, `ranking feature`
- 序列特征：`behavior sequence`, `sequential recommendation`, `user behavior`, `long sequence`, `interest`
- CTR/ranking：`CTR prediction`, `ranking`, `recommender`, `recommendation`

LLM 输出必须是 JSON，错误写入 `llm_error`，不能被当作低相关论文。

## Zotero 策略

Zotero 分两层：

1. Artifact export：始终生成 RIS/BibTeX/CSV，保证用户可以手动导入。
2. Local sync：如果 Zotero 运行且本地接口可用，则尝试同步条目；失败只记录，不中断整个 workflow。

去重优先级：

1. DOI。
2. arXiv ID。
3. Semantic Scholar paperId。
4. 标题规范化匹配。

## 报告结构

HyFormer 验收报告包含：

- 任务和运行环境。
- seed 论文信息。
- citation expansion 结果。
- API 限制和缺口。
- 相关论文表。
- 方法拼图：
  - 特征交叉/非序列特征建模。
  - 行为序列建模。
  - co-action / feature-sequence fusion。
  - one-transformer / unified architecture。
  - scaling 方向。
- Zotero-ready 文件位置。
- 后续精读建议。

## v0 取舍

- 不做 GUI。
- 不保证下载所有 PDF。
- citation graph 覆盖依赖公开 API；最新论文 citation 为空时，报告必须明确说明。
- 子 Agent 精读不在 v0 中自动调用；v0 先产出可派发的阅读清单和报告，后续可按 `docs/论文阅读协议.md` 对高优先级论文派发精读。
