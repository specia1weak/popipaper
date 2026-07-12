# PopiPaper 搜索与快检链路

## 目标边界

PopiPaper 的主任务是尽快完成：

```text
确定会议/年份候选池
  -> 得到标题和稳定标识符
  -> 补齐可用摘要
  -> 按主题筛选
  -> 生成 Zotero 可导入文件
  -> 可选同步 Zotero / 下载 PDF
```

PDF 结构解析（例如 Docling）属于入选后的阅读阶段，不参与候选池完整性判断。

## 统一 source 协议

所有召回源实现：

```python
SearchSource.search(SearchRequest) -> SearchResult
```

并输出统一的 `PaperMeta`。核心字段包括标题、作者、年份、venue、摘要、DOI、arXiv/S2/OpenAlex ID、多个 PDF 候选、来源 lineage 和 source-specific metadata。

`SearchResult` 不只返回论文，还必须返回：

- `SearchCoverage`：请求、覆盖和缺失的 venue/year scopes，以及是否可宣称完整。
- `SearchDiagnostic`：unsupported、限流、分页不完整、DBLP 1000 条上限、用户主动截断等信息。
- `raw_count`、`filtered_count`、`truncated`：让“没找到”和“没拉完”可区分。

## 自动路由

### 会议与年份

```text
PaperCopilot
  -> 仅把缺失的 scope 交给 DBLP
  -> DBLP 无映射、失败或触及 1000 条上限时再查 OpenAlex
```

PaperCopilot 数据集一旦存在，就定义该会议/年份的本地候选池。用户使用 `--limit` 只代表主动限制返回量，不会触发另一个 source 混入并改变候选池边界。

OpenAlex 是有用的在线 fallback 和 OA locator，但当前实现不会把它标为“会议全量覆盖”。因此 DBLP 达到上限后，即使 OpenAlex 找到更多结果，该 scope 仍在 `unresolved_scopes` 中，报告不会制造完整性假象。

### 标题、自由文本和标识符

- 标题：Semantic Scholar -> OpenAlex -> arXiv。
- DOI/arXiv/S2 标识符：Semantic Scholar 精确解析。
- 自由文本：OpenAlex + Semantic Scholar；结果进入统一 catalog 去重。

## DBLP 搜索是否规范

当前 DBLP 调用使用官方 publication search API：

```text
GET https://dblp.org/search/publ/api
q=venue:KDD$ year:2025$
h=<page size>
f=<offset>
c=0
format=json
```

`$` 把 venue/year token 约束为完整 token。仅依赖文本搜索仍不够，所以返回结果还会做三层审计：

1. DBLP record key 必须匹配配置过的前缀，例如 KDD 对应 `conf/kdd/`。
2. `info.year` 必须等于请求年份。
3. `info.type` 必须是 `Conference and Workshop Papers`，排除 proceedings editorship 等记录。

会议别名必须进入审核过的映射，例如 `NeurIPS/NIPS -> conf/nips/`，而不是把任意用户字符串直接当作 venue key。

需要保留两个限制：

- DBLP publication search 最多暴露 1000 个命中。大规模 venue/year（例如部分 NeurIPS 年份）会报告 `dblp_search_cap_reached`，不能宣称全量。
- DBLP 的 year 是书目记录的出版年。它通常等于会议年，但 proceedings 跨年时不应被解释为会议官方接收年份。

DBLP 官方说明：

- [How to use the dblp search API](https://dblp.org/faq/How+to+use+the+dblp+search+API.html)
- [DBLP query syntax](https://dblp.org/faq/1474589.html)
- [Why DBLP does not provide abstracts](https://dblp.org/faq/1474740.html)
- [Proceedings year semantics](https://dblp.org/faq/16154785.html)

## DBLP 与 Semantic Scholar 如何搭配

DBLP 是高质量书目召回源，但它有意不收摘要。因此默认 `search` 完成召回后，会对摘要缺失或不可用的记录运行 `SemanticScholarEnricher`。

匹配顺序：

1. 优先使用已有 S2 ID、DOI 或 arXiv ID。批量接口每批最多 500 条，适合 DBLP 中普遍带 DOI 的记录。
2. 标识符返回仍要求标题相似度至少 0.70，防止坏 DOI/错误 ID 把另一篇论文的摘要粘过来。
3. 没有标识符、标识符未命中或身份校验失败时，按完整标题取 Semantic Scholar 前 5 个结果。
4. 标题回退要求标题相似度至少 0.90；有年份时允许最多相差 1 年；双方都有作者时必须存在作者重合。
5. 没有候选通过校验就记录 `no_confident_match`，保留空摘要，不做猜测式绑定。

批量标识符请求失败时会记录 `batch_identifier_lookup_failed`，随后仍尝试严格的标题回退。所有 enrich 结果、匹配方式、标题相似度、修改字段和 diagnostics 都写入 `state/enrichment_runs.jsonl`。

Semantic Scholar API 文档：[Academic Graph API](https://api.semanticscholar.org/api-docs/)。

## OpenAlex 和 arXiv 要不要再补摘要

判断标准是“摘要是否缺失”，不是 source 名字：

- arXiv Atom feed 的 `summary` 就是摘要，正常记录无需再查 Semantic Scholar。
- OpenAlex 有 `abstract_inverted_index` 时，PopiPaper 会按 token position 重建摘要，也无需重复补全。
- OpenAlex 不是每条 work 都有 abstract；这类空摘要仍可进入 Semantic Scholar enrich。
- PaperCopilot 数据集如果已经含有完整摘要，同样直接跳过；若本地记录只有标题，也可以补全。

因此实际默认中 DBLP 是最主要的 enrich 对象，但实现保持 source-neutral，能够处理任何来源的缺失元数据。

## PDF 候选与 Zotero

`PaperMeta.pdf_urls` 保留所有来源给出的候选。候选优先级大致是：

```text
arXiv direct PDF
  -> PMC / bioRxiv / medRxiv
  -> 显式 .pdf 或 /pdf URL
  -> OpenReview
  -> 其他 URL
  -> DOI landing page
```

`fetch` 先查 Zotero 本地 PDF 附件；没有附件时按顺序逐个下载候选。只有响应体具有 PDF magic bytes 或 PDF content-type 才接受，landing page/失效 URL 会自动尝试下一个候选。失败明细写入 `papers/pdf_copy_errors.json`。

`quickscan` 默认只导出 RIS/BibTeX/CSV。`--sync-zotero` 和 `--fetch-pdfs` 是显式副作用开关。

## 可恢复的 workspace 状态

每个 workspace 的新搜索文件包括：

```text
state/paper_meta.jsonl       # source-neutral catalog，保留多来源和多个 PDF 候选
state/source_plan.json       # 最近一次路由、coverage 和 diagnostics
state/search_runs.jsonl      # 搜索运行历史
state/enrichment_runs.jsonl  # 摘要补全运行历史
candidates/search_results.csv
reports/quickscan_report.md
```

目标驱动模式还会保存：

```text
state/research_objective.json
state/search_target.json
state/search_policy.json
state/screening_target.json
state/screening_runs.jsonl
state/prompt_runs.jsonl
```

`SearchTarget` 负责宽召回语义，`ScreeningTarget` 负责严格纳入/排除标准；
source-specific query 和 LLM prompt 都是从 target 编译出来的可审计执行产物。
完整说明见 [`target-driven-search.md`](target-driven-search.md)。

重复搜索会 upsert 到 catalog，不重复添加同一篇论文；重复 enrich 默认只选择仍缺摘要的记录。`source_plan.json` 中：

- `complete=false + result_truncated` 可表示数据集存在但用户主动使用 `--limit`；这不是 source 缺口。
- `dblp_search_cap_reached`、`pagination_incomplete` 或 `source_error` 表示真实的覆盖风险。
- `unresolved_scopes` 是最终仍不能宣称覆盖完整的 scope。

## 常用命令

```powershell
# 只看规划，不访问论文 API
uv run popipaper sources coverage --venue KDD --year 2025

# 召回并默认补全缺失摘要
uv run popipaper search kdd-2025 --venue KDD --year 2025

# 分开执行，便于检查召回边界
uv run popipaper search kdd-2025 --venue KDD --year 2025 --no-enrich
uv run popipaper enrich kdd-2025

# 搜索、摘要补全、主题筛选、Zotero artifact、报告
uv run popipaper quickscan kdd-rec `
  --venue KDD --year 2025 `
  --query recommendation `
  --topic "recommendation systems" `
  --min-score 3

# 显式下载筛选后的 PDF
uv run popipaper fetch kdd-rec --min-score 3
```
