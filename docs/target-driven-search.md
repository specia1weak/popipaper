# Target-driven search and screening

PopiPaper separates four concerns that used to be mixed into a query string:

```text
ResearchObjective
  ├─ SearchTarget      what should be recalled
  └─ ScreeningTarget   what should be accepted

SearchTarget + SearchPolicy
  -> SourceSearchPlan[]
  -> SourceQuery[]
  -> SearchResult

ScreeningTarget
  -> deterministic rules and/or a versioned LLM PromptSpec
  -> ScreeningDecision[]
```

The domain objects live in `src/popipaper/sources/targets.py`.

## Why targets are separate

Search is intentionally broader than screening. For example, a search for
generative recommendation may recall `generative retrieval`, `semantic ID`,
`item tokenization`, and `autoregressive recommendation`. The screening target
can then require that a paper actually generates an item or identifier and
exclude explanation-only or augmentation-only work.

Changing a `ScreeningTarget` does not require repeating metadata search.
Changing a `SearchTarget` recompiles source plans but can reuse raw API cache.
Every target has an ID, version, and stable content hash.

## Core objects

### `ResearchObjective`

Stores the research question, background, desired output, and the two targets.
It contains no API syntax or model-specific prompt.

### `SearchTarget`

Stores:

- required, optional, and excluded `ConceptGroup` values;
- venue/year scopes;
- arXiv submission years, publication years, and subject categories;
- seed identifiers and titles;
- a versioned research question.

It does not contain page sizes, API limits, or source-specific query syntax.

### `SearchPolicy`

Stores execution choices:

- `exhaustive`, `balanced`, or `focused` recall mode;
- source selection and result budgets;
- page size and online-fallback policy;
- enrichment and PDF-resolution flags.

In exhaustive mode PaperCopilot reads the whole available venue/year dataset
without applying a topical prefilter. DBLP also returns the venue bibliography;
content judgment remains a screening responsibility.

### `SourceSearchPlan` and `SourceQuery`

Every source first compiles a plan and then executes it. Plans preserve exact
query text, filters, expected coverage, target hash/version, budgets, and
diagnostics. `popipaper plan` shows these plans without calling paper APIs.

Source semantics differ deliberately:

- PaperCopilot compiles local dataset snapshots.
- DBLP compiles audited `venue:...$ year:...$` bibliography queries.
- arXiv compiles multiple title/abstract/category/date Boolean queries.
- OpenAlex and Semantic Scholar currently use the compatible default compiler.

### `ScreeningTarget`

Stores inclusion and exclusion criteria, required criteria, positive/negative
signals, score bands, evidence requirements, and metadata-insufficiency policy.
It remains model-independent.

`render_screening_prompt()` creates a versioned `PromptSpec`. LLM results can
return criterion-level evidence, inclusion status, model, and prompt hash.
The latest decisions remain in `state/screening.jsonl`; complete per-run
decision snapshots remain in `state/screening_runs.jsonl`.

## arXiv query planning

PopiPaper no longer joins all keywords into one quoted phrase. A target can
compile into several query families:

```text
(ti:"generative recommendation" OR abs:"generative recommendation")

(ti:"generative recommendation" OR abs:"generative recommendation")
AND (ti:"semantic ID" OR abs:"semantic ID")

(ti:generative OR abs:generative)
AND (ti:recommendation OR abs:recommendation)
```

Subject categories, submission years, and exclusions are added structurally:

```text
AND (cat:cs.IR OR cat:cs.LG)
AND submittedDate:[202501010000 TO 202512312359]
ANDNOT (ti:"explanation only" OR abs:"explanation only")
```

Execution observes the official 2,000-result page maximum, the 30,000-result
query ceiling, and a default three-second delay between uncached API calls.
Multiple query variants receive a fair first-page allocation instead of letting
the first phrase consume the complete result budget. `opensearch:totalResults`
is parsed and truncation remains visible.

arXiv search is still metadata-field lexical recall, not formal venue coverage
or semantic completeness. Submission year is not publication year.

## CLI

Compile and inspect without network search:

```powershell
uv run popipaper plan generative-rec `
  --source arxiv `
  --query "generative recommendation" `
  --include-concept "semantic ID" `
  --exclude-concept "explanation only" `
  --arxiv-category cs.IR `
  --arxiv-category cs.LG `
  --submitted-year 2025 `
  --limit 200
```

Inspect persisted targets:

```powershell
uv run popipaper target show generative-rec
```

Apply the example bundle and run it:

```powershell
uv run popipaper target apply generative-rec `
  --file docs/target-bundle.example.json

uv run popipaper plan generative-rec `
  --target-file docs/target-bundle.example.json

uv run popipaper quickscan generative-rec `
  --target-file docs/target-bundle.example.json
```

Existing `--query`, `--keyword`, `--venue`, `--year`, and `--scope` commands
remain supported. They construct a compatible version-1 target internally.

## Workspace state

```text
state/research_objective.json
state/search_target.json
state/search_policy.json
state/screening_target.json
state/source_plan.json
state/search_runs.jsonl
state/enrichment_runs.jsonl
state/screening_runs.jsonl
state/prompt_runs.jsonl
```

Search runs retain every executed `SourceSearchPlan`, including exact source
queries. Screening runs retain target hash/version and complete decision
snapshots. Prompt runs retain template ID/version, model, and prompt hash.
