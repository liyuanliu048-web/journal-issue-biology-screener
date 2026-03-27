# Biology Screening Schema

Write the curated biology output as a JSON object with these top-level fields:

- `source_manifest_path`: absolute path to the raw collector JSON
- `created_at_utc`: UTC timestamp
- `journal`: journal label
- `volume`: target volume
- `issue`: target issue or empty string
- `total_source_articles`: integer
- `articles`: list of included biology-relevant articles

Each article in `articles` should preserve the useful source metadata and add the biology-screening fields:

- `title`
- `doi`
- `doi_url`
- `article_url`
- `journal`
- `publisher`
- `volume`
- `issue`
- `published_date`
- `type`
- `subjects`
- `abstract_text`
- `author_display`
- `biology_domain`
- `confidence`
- `include_reason`
- `evidence`

Use `biology_domain` for the main biological area, for example:

- `microbiology`
- `cell-biology`
- `genetics`
- `immunology`
- `neuroscience`
- `ecology-evolution`
- `plant-biology`
- `biochemistry`
- `biomedical`
- `other-biology`

Use `confidence` as `high`, `medium`, or `low`.

Minimal example:

```json
{
  "source_manifest_path": "D:\\journal-screening\\science-v387-i6741\\science_v387_i6741_articles.json",
  "created_at_utc": "2026-03-27T18:30:00Z",
  "journal": "Science",
  "volume": "387",
  "issue": "6741",
  "total_source_articles": 134,
  "articles": [
    {
      "title": "Hedonic eating is controlled by dopamine neurons that oppose GLP-1R satiety",
      "doi": "10.1126/science.adx1234",
      "doi_url": "https://doi.org/10.1126/science.adx1234",
      "article_url": "https://www.science.org/doi/10.1126/science.adx1234",
      "journal": "Science",
      "publisher": "American Association for the Advancement of Science (AAAS)",
      "volume": "387",
      "issue": "6741",
      "published_date": "2025-03-28",
      "type": "journal-article",
      "subjects": [
        "Neuroscience"
      ],
      "abstract_text": "Abstract text here.",
      "author_display": "Author A; Author B",
      "biology_domain": "neuroscience",
      "confidence": "high",
      "include_reason": "The paper studies neural control of feeding behavior.",
      "evidence": [
        "The title is explicitly about dopamine neurons and satiety.",
        "The subject metadata includes neuroscience."
      ]
    }
  ]
}
```
