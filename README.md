# PopiPaper

PopiPaper is a workspace-first literature quick-inspection tool. Its primary path is now
`venue/year recall -> abstract enrichment -> screening -> Zotero export -> optional PDF fetch`.
Citation expansion and the original HyFormer workflow remain available, but PDF parsing is intentionally downstream of discovery and selection.

## Literature Quickscan

Inspect source availability before making network requests:

```powershell
uv run popipaper sources list
uv run popipaper sources coverage --venue ICLR --year 2025
```

Search or run the whole reversible quickscan path:

```powershell
uv run popipaper search iclr-ranking `
  --venue ICLR --year 2025 `
  --query recommendation

uv run popipaper quickscan kdd-ranking `
  --venue KDD --year 2025 `
  --query recommendation `
  --topic "recommendation systems" `
  --min-score 3
```

Automatic venue/year routing is:

```text
PaperCopilot local dataset
  -> DBLP for scopes not present locally
  -> OpenAlex for unresolved or DBLP-cap-limited scopes
```

`search` enriches only missing abstracts with Semantic Scholar by default; use
`--no-enrich` to separate recall from enrichment. DBLP supplies bibliography but
no abstracts. arXiv supplies its Atom `summary`, and OpenAlex reconstructs its
abstract inverted index when one is available, so those records are not sent to
Semantic Scholar unless their abstract is actually missing or unusable.

`quickscan` writes workspace state, screening results, Zotero-ready RIS/BibTeX/CSV,
and `reports/quickscan_report.md`. It does not modify Zotero or download PDFs unless
`--sync-zotero` or `--fetch-pdfs` is explicitly supplied.

See [docs/search-and-quickscan.md](docs/search-and-quickscan.md) for source guarantees,
DBLP/Semantic Scholar matching rules, resumable artifacts, and failure semantics.

Search and screening intent can also be stored as versioned target objects.
Preview the source-specific queries without calling paper APIs:

```powershell
uv run popipaper plan generative-rec `
  --source arxiv `
  --query "generative recommendation" `
  --include-concept "semantic ID" `
  --arxiv-category cs.IR `
  --submitted-year 2025 `
  --limit 100

uv run popipaper target apply generative-rec `
  --file docs/target-bundle.example.json

uv run popipaper quickscan generative-rec `
  --target-file docs/target-bundle.example.json
```

See [docs/target-driven-search.md](docs/target-driven-search.md) for the
`ResearchObjective`, `SearchTarget`, `SearchPolicy`, `SourceSearchPlan`, and
`ScreeningTarget` contracts.

The first acceptance workflow is:

```powershell
uv run popipaper workflow hyformer-puzzle
```

It creates or resumes:

```text
workspaces/hyformer-unified-modeling/
```

and writes:

- citation metadata under `state/`
- API cache under `raw/`
- optional PaperCopilot offline imports under `state/papers.jsonl`
- candidate tables under `candidates/`
- Zotero-ready RIS/BibTeX/CSV under `zotero/`
- workspace-local PDFs and file manifests under `papers/` when requested
- the final report under `reports/`
- Zotero PDF attachment status under `zotero/zotero_pdf_verification.json`

## Common Commands

```powershell
uv run popipaper doctor
uv run popipaper workspace init hyformer-unified-modeling
uv run popipaper workspace status hyformer-unified-modeling
uv run popipaper sources list
uv run popipaper sources coverage --venue ICLR --year 2025
uv run popipaper search literature-map --venue ICLR --year 2025 --query recommendation
uv run popipaper enrich literature-map
uv run popipaper quickscan literature-map --venue ICLR --year 2025 --query recommendation --topic "recommendation systems"
uv run popipaper fetch literature-map --min-score 3
uv run popipaper workflow hyformer-puzzle --help
uv run popipaper papercopilot list
uv run popipaper papercopilot import feature-cross-recommend-2025-2026 --dataset iclr2026 --dataset icml2025 --dataset nips2025 --keyword recommend
uv run popipaper zotero sync hyformer-unified-modeling --min-score 3 --reimport-missing-pdf
uv run popipaper papers materialize hyformer-unified-modeling --min-score 4
uv run popipaper reading plan hyformer-unified-modeling --min-score 4 --limit 12
uv run popipaper reading status hyformer-unified-modeling
```

PaperCopilot JSON data is used for offline venue-level screening. It lives under
`D:\pyprojects\popipaper\data\papercopilot\*.json`, with a fallback to the legacy
`D:\pyprojects\search-papers\data\paper_search\papercopilot\*.json` directory.
These files are large and ignored by git. For the source split between
PaperCopilot and API metadata enrichment, see
[docs/papercopilot-data-source.md](docs/papercopilot-data-source.md).

For details on how PopiPaper attaches PDFs to Zotero items and why existing
metadata-only items are re-imported instead of modified in place, see
[docs/zotero-pdf-attachment.md](docs/zotero-pdf-attachment.md).

To place selected PDFs directly under a workspace, run `fetch` or `papers materialize`.
It first tries to copy Zotero PDF attachments, then tries every ranked PDF candidate
retained in `state/paper_meta.jsonl`. Each HTTP response is validated as a PDF;
an invalid landing page falls through to the next candidate. If a screened paper
still has no plausible direct PDF but does have a DOI, PopiPaper performs one exact
OpenAlex lookup for open-access PDF locations. Remaining failures are recorded with
DOI and manual-download links rather than triggering additional resolver services.
It writes:

```text
workspaces/<workspace>/papers/pdfs/
workspaces/<workspace>/papers/paper_files.csv
workspaces/<workspace>/papers/missing_pdfs.csv
workspaces/<workspace>/papers/pdf_copy_summary.json
```

For the paper-reading workflow migrated from the legacy project, see
[docs/paper-reading-protocol.md](docs/paper-reading-protocol.md). The `reading
plan` command creates `reading/index.csv`, `reading/state.md`, per-paper
sub-agent task files, and note templates from the screened workspace papers.

## Environment

PopiPaper reads secrets from environment variables and `.env` files. Secret values should stay in `.env`; do not commit that file.

Loading priority:

1. Existing OS/process environment variables.
2. `POPIPAPER_ENV_FILE`, if set.
3. `D:\pyprojects\popipaper\.env`.
4. Legacy fallback: `D:\pyprojects\search-papers\.env`.
5. Built-in defaults for non-secret settings such as `POPIPAPER_LLM_BASE_URL` and `POPIPAPER_LLM_MODEL`.

There is a template at `.env.example`. The working `.env` in this project root was copied from the legacy `search-papers` project so this new package can run independently.

Useful variables:

```dotenv
POPIPAPER_S2_API_KEY=...
POPIPAPER_OPENALEX_API_KEY=...
POPIPAPER_LLM_API_KEY=...
POPIPAPER_LLM_BASE_URL=https://api.deepseek.com/v1
POPIPAPER_LLM_MODEL=deepseek-chat
```

Create a free OpenAlex key at <https://openalex.org/settings/api>. PopiPaper uses it
for OpenAlex metadata and exact DOI lookups; the key is never written into workspace
state or cache files. The official `OPENALEX_API_KEY` environment variable is also
accepted. No API key is required for the rule-based HyFormer workflow, but API keys
improve Semantic Scholar and OpenAlex coverage and rate limits.
