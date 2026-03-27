---
name: journal-issue-biology-screener
description: Collect article metadata for a specified journal volume or issue, screen the results for biology-relevant papers, and export the curated set to JSON and Excel. Use when Codex needs to handle PNAS, Nature, Nature Microbiology, Science, or Cell requests such as collecting all articles from a target volume or issue, filtering for biology-related papers, or exporting the curated results to Excel. For Nature Portfolio pages, exclude non-research content and keep only research article content.
---

# Journal Issue Biology Screener

## Overview

Use this skill as a four-step workflow:

1. collect a normalized JSON manifest for the requested volume or issue
2. screen the collected records for biology relevance with Codex itself
3. save the curated biology subset as JSON
4. export the curated JSON to Excel

The bundled collector intentionally uses Crossref metadata instead of scraping publisher HTML. This is the reliable default because `pnas.org`, `science.org`, and `cell.com` often present Cloudflare or browser-verification pages to scripted HTTP clients.

## Supported Inputs

Supported journal keys:

- `pnas`
- `nature`
- `nature-microbiology`
- `science`
- `cell`

Supported URL inputs:

- `https://www.pnas.org/loi/pnas`
- `https://www.pnas.org/toc/pnas/<volume>/<issue>`
- `https://www.nature.com/nmicrobiol/volumes/<volume>`
- `https://www.nature.com/nmicrobiol/volumes/<volume>/issues/<issue>`
- `https://www.nature.com/nature/volumes/<volume>`
- `https://www.nature.com/nature/volumes/<volume>/issues/<issue>`
- `https://www.science.org/loi/science`
- `https://www.science.org/toc/science/<volume>/<issue>`
- `https://www.cell.com/cell/home`
- `https://www.cell.com/cell/archive`

If the entry URL is only a home/archive/LOI page, still provide `--volume`, and provide `--issue` when the user wants a single issue.

## Workflow

### 1. Collect Raw Article Metadata

Run the collector script at [collect_journal_issue_articles.py](C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\collect_journal_issue_articles.py).

Example by journal key:

```powershell
python "C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\collect_journal_issue_articles.py" `
  --journal pnas `
  --volume 121 `
  --issue 1 `
  --output-dir "D:\journal-screening\pnas-v121-i1"
```

Example by entry URL:

```powershell
python "C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\collect_journal_issue_articles.py" `
  --entry-url "https://www.nature.com/nmicrobiol/volumes/9/issues/1" `
  --output-dir "D:\journal-screening\nmicrobiol-v9-i1"
```

Example with archive/home URL plus explicit identifiers:

```powershell
python "C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\collect_journal_issue_articles.py" `
  --entry-url "https://www.cell.com/cell/home" `
  --volume 189 `
  --issue 6 `
  --output-dir "D:\journal-screening\cell-v189-i6"
```

The collector writes one JSON manifest with:

- request metadata
- journal metadata
- scan summary
- normalized article records

Nature-specific rule:

- For `nature.com` journals in this skill, scan the actual Nature issue/article pages and exclude non-research content such as `Editorial`, `News`, `News & Views`, `Comment`, `Correspondence`, `Perspective`, `Research Briefing`, and corrections.
- Keep only research content confirmed by Nature's current page metadata, primarily records classified as `Article`, `Analysis`, or `Resource`.

### 2. Screen For Biology-Relevant Articles

Read the generated manifest and the schema reference at [screening-schema.md](C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\references\screening-schema.md).

When screening:

- use `title`, `subtitle`, `subjects`, `abstract_text`, `journal`, and `type`
- keep borderline records if the biology connection is central and explain why
- exclude physics, chemistry, math, policy, engineering, astronomy, and materials papers unless the biology relevance is explicit and central
- preserve the original article metadata in the curated output
- write JSON only, not Markdown, for the curated file

Default curated output path:

- `<output-dir>\biology_articles.json`

### 3. Export The Curated JSON To Excel

Run the exporter at [export_biology_excel.py](C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\export_biology_excel.py).

```powershell
python "C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\export_biology_excel.py" `
  --input-json "D:\journal-screening\pnas-v121-i1\biology_articles.json" `
  --output-xlsx "D:\journal-screening\pnas-v121-i1\biology_articles.xlsx"
```

The workbook contains:

- `articles`: flat table for the curated biology articles
- `summary`: source manifest metadata and export metadata

## Output Convention

Recommended output files inside the run folder:

- `*_articles.json`: raw collected article manifest from the collector script
- `biology_articles.json`: Codex-written curated biology subset
- `biology_articles.xlsx`: Excel export created from the curated JSON

## Resources

- [collect_journal_issue_articles.py](C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\collect_journal_issue_articles.py): fetch and normalize article metadata for the supported journals
- [export_biology_excel.py](C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\scripts\export_biology_excel.py): flatten curated biology JSON into an `.xlsx` workbook
- [screening-schema.md](C:\Users\c2060931\.codex\skills\journal-issue-biology-screener\references\screening-schema.md): expected shape for the curated biology JSON
