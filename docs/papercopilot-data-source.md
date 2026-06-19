# PaperCopilot 离线数据源

## 结论

PopiPaper 不能只靠 Semantic Scholar、OpenAlex、arXiv API 查 metadata。API 适合解析论文、扩展引用图、补 DOI/PDF/引用数，但不适合替代会场级全量候选池。

PaperCopilot 在新架构中的定位是：**离线会场论文库，用于按年份、会议和关键词快速粗筛候选论文**。例如搜索 2025-2026 年三大会或推荐相关会议中的 `recommend`、`feature interaction`、`cross feature` 论文时，应先从 PaperCopilot JSON 批量导入，再用规则或 LLM 做细筛。

## 数据位置

新项目本地数据目录：

```text
D:\pyprojects\popipaper\data\papercopilot\*.json
```

兼容旧项目 fallback：

```text
D:\pyprojects\search-papers\data\paper_search\papercopilot\*.json
```

当前已迁移的数据集包括：

```text
aaai2025.json
acl2024.json
acl2025.json
emnlp2024.json
iclr2022.json
iclr2023.json
iclr2024.json
iclr2025.json
iclr2026.json
icml2021.json
icml2022.json
icml2023.json
icml2024.json
icml2025.json
kdd2023.json
kdd2024.json
nips2021.json
nips2022.json
nips2023.json
nips2024.json
nips2025.json
www2024.json
www2025.json
```

这些 JSON 总量较大，约 468 MB。项目用 `.gitignore` 忽略：

```text
data/papercopilot/*.json
```

因此 clone 新项目后，如果看不到这些文件，需要从旧项目复制，或者把旧项目数据目录保留在 fallback 路径。推荐复制命令：

```powershell
New-Item -ItemType Directory -Force D:\pyprojects\popipaper\data\papercopilot
Copy-Item D:\pyprojects\search-papers\data\paper_search\papercopilot\*.json D:\pyprojects\popipaper\data\papercopilot\
```

## 常用命令

列出本地可用数据集：

```powershell
uv run popipaper papercopilot list
```

如果需要统计每个 JSON 的行数：

```powershell
uv run popipaper papercopilot list --count-rows
```

按关键词导入某个数据集到 workspace：

```powershell
uv run popipaper papercopilot import feature-cross-2026 --dataset iclr2026 --keyword recommend
```

一次导入多个数据集：

```powershell
uv run popipaper papercopilot import feature-cross-2025-2026 `
  --dataset iclr2026 `
  --dataset icml2025 `
  --dataset nips2025 `
  --dataset www2025 `
  --dataset kdd2024 `
  --keyword recommend
```

`--limit` 是每个 dataset 内的限制，不是全局限制：

```powershell
uv run popipaper papercopilot import papercopilot-smoke --dataset iclr2026 --keyword recommend --limit 5
```

默认会过滤明确 reject、withdraw、desk reject 的记录。调试全量数据时可以关闭过滤：

```powershell
uv run popipaper papercopilot import raw-iclr2026 --dataset iclr2026 --include-rejected
```

默认保留空 status 记录，因为部分数据集，尤其是 KDD/WWW 这类页面抓取型数据，可能没有稳定的接收状态字段。若只想保留显式 accepted/poster/oral/spotlight/conditional 记录：

```powershell
uv run popipaper papercopilot import strict-iclr2026 --dataset iclr2026 --exclude-empty-status
```

## 与 API source 的分工

| Source | 主要用途 | 优点 | 局限 |
| --- | --- | --- | --- |
| PaperCopilot JSON | 会场级粗筛、按会议年份批量找候选 | 离线、快、覆盖整批 conference submissions | citation graph、DOI、引用数、PDF 可用性不稳定 |
| Semantic Scholar | 标题解析、引用/被引扩展、引用数、论文详情 | citation graph 强，适合从 seed paper 外扩 | 最新会议或 OpenReview 论文可能收录滞后 |
| OpenAlex | DOI、venue、OA URL 补充 | 覆盖广，适合作 fallback | 推荐系统会议论文细粒度召回不一定好 |
| arXiv | arXiv ID/URL 解析，最新预印本兜底 | 新论文及时 | 会议状态、引用关系不足 |

推荐工作流是：

1. 用 PaperCopilot 按会议、年份、关键词导入候选。
2. 用 `screen` 做主题相关性打分。
3. 用 Semantic Scholar/OpenAlex/arXiv 补 citation graph、DOI、PDF URL。
4. 用 `zotero export` 或 `zotero sync` 同步到 Zotero。
5. 用 `reading plan` 生成精读队列和子 Agent 任务包。

这不是硬性要求。PopiPaper 不排斥“无粗筛、全量交给 LLM 评价”的模式：当候选池来自 PaperCopilot 这种结构化会场数据，且 DeepSeek API 成本和额度都可接受时，优先保证查询覆盖和召回准确性。规则关键词粗筛只是为了省 token、加速和降低噪声；如果粗筛会漏掉关键论文，就应该放宽关键词，甚至只按会议年份导入，再让 LLM 对全量候选做细粒度判断。

## 字段映射

PaperCopilot 原始行会被映射到 `Paper`：

| Paper 字段 | PaperCopilot 来源 |
| --- | --- |
| `paper_id` | `papercopilot:{dataset}:{id}`，没有 id 时使用标题 hash |
| `title` | `title` |
| `authors` | `author` |
| `year` | dataset 文件名，例如 `iclr2026` |
| `venue` | dataset 文件名中的会议名，`nips` 会映射为 `NeurIPS` |
| `abstract` | `abstract` |
| `url` | 优先 `openreview`，其次 `site` 或 `project` |
| `pdf_url` | `pdf` |
| `source` | `papercopilot` |
| `raw` | status、track、primary_area、keywords、tldr、github、rating 等压缩字段 |

## 在特征交叉任务中的用法

用户提出的“25-26 年三大会 + 推荐六大会，粗筛只筛 recommend，剩下交给 DeepSeek API”更适合从 PaperCopilot 开始，而不是直接 API 搜索关键词。

可先建立一个独立 workspace：

```powershell
uv run popipaper papercopilot import feature-cross-recommend-2025-2026 `
  --dataset iclr2026 `
  --dataset iclr2025 `
  --dataset icml2025 `
  --dataset nips2025 `
  --dataset www2025 `
  --dataset kdd2024 `
  --keyword recommend
```

之后再筛“非序列、DCN 类、更高效特征交叉”：

```powershell
uv run popipaper screen feature-cross-recommend-2025-2026 --use-llm
uv run popipaper zotero export feature-cross-recommend-2025-2026 --min-score 3
```

如果 Zotero 正在运行且本地接口可用：

```powershell
uv run popipaper zotero sync feature-cross-recommend-2025-2026 --min-score 3 --reimport-missing-pdf
```

## 维护约定

- 新增 PaperCopilot JSON 时，直接放入 `data/papercopilot/`。
- 不把大 JSON 提交进 git。
- CLI 必须能在没有本地 JSON 时 fallback 到旧项目路径。
- 报告中需要注明候选来源，避免把 PaperCopilot 离线粗筛结果误认为 citation graph 结果。
- API key 放在 OS 环境变量或 `.env`，不要写入代码或文档。
