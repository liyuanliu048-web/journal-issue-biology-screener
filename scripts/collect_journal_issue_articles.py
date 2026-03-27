#!/usr/bin/env python3
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CROSSREF_BASE = "https://api.crossref.org"
DEFAULT_PAGE_SIZE = 1000
DEFAULT_PAGE_LIMIT = 40
DEFAULT_REQUEST_DELAY_SECONDS = 0.5
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
)
SELECT_FIELDS = (
    "DOI,title,subtitle,URL,volume,issue,type,subject,abstract,publisher,"
    "container-title,short-container-title,author,published-print,published-online,"
    "issued,page,article-number"
)

NATURE_MICROBIOLOGY_URL_RE = re.compile(
    r"^https?://(?:www\.)?nature\.com/nmicrobiol/volumes/(?P<volume>\d+)"
    r"(?:/issues/(?P<issue>\d+))?/?$",
    re.I,
)
NATURE_URL_RE = re.compile(
    r"^https?://(?:www\.)?nature\.com/nature/volumes/(?P<volume>\d+)"
    r"(?:/issues/(?P<issue>\d+))?/?$",
    re.I,
)
PNAS_TOC_URL_RE = re.compile(
    r"^https?://(?:www\.)?pnas\.org/toc/pnas/(?P<volume>\d+)/(?P<issue>\d+)/?$",
    re.I,
)
PNAS_LOI_URL_RE = re.compile(r"^https?://(?:www\.)?pnas\.org/loi/pnas/?$", re.I)
SCIENCE_TOC_URL_RE = re.compile(
    r"^https?://(?:www\.)?science\.org/toc/science/(?P<volume>\d+)/(?P<issue>\d+)/?$",
    re.I,
)
SCIENCE_LOI_URL_RE = re.compile(r"^https?://(?:www\.)?science\.org/loi/science/?$", re.I)
CELL_HOME_URL_RE = re.compile(
    r"^https?://(?:www\.)?cell\.com/cell/(?:home|archive)/?$",
    re.I,
)
META_TAG_RE = re.compile(r"<meta\s+(?P<attrs>[^>]+)>", re.I)
ATTR_RE = re.compile(r'([A-Za-z_:][-A-Za-z0-9_:.]*)=(?:"([^"]*)"|\'([^\']*)\')')
NATURE_ISSUE_LINK_RE_TEMPLATE = r'href=(?:"|\')?(?P<href>/{slug}/volumes/{volume}/issues/\d+)(?:"|\')?'
NATURE_ARTICLE_BLOCK_RE = re.compile(
    r'<article class="u-full-height c-card c-card--flush".*?</article>',
    re.S,
)
NATURE_ARTICLE_HREF_RE = re.compile(
    r'href=(?:"|\')?(?P<href>/articles/[^"\'\s>]+)(?:"|\')?',
    re.I,
)
NATURE_ARTICLE_TITLE_RE = re.compile(
    r'data-track-label="link"[^>]*>(?P<title>.*?)</a>',
    re.S,
)
NATURE_ARTICLE_TYPE_RE = re.compile(
    r'<span class="c-meta__type">(?P<typ>.*?)</span>',
    re.S,
)
NATURE_ABSTRACT_RE = re.compile(
    r'<div class="c-article-section__content" id="Abs1-content">(?P<abstract>.*?)</div>',
    re.S,
)
NATURE_RESEARCH_CARD_TYPES = {"article", "analysis", "resource"}
NATURE_RESEARCH_PAGE_TYPES = {"article", "analysis", "resource"}
NATURE_RESEARCH_PAGE_SECTIONS = {"originalpaper", "analysis", "resource"}


@dataclass(frozen=True)
class JournalConfig:
    key: str
    label: str
    issn: str
    default_entry_url: str
    aliases: tuple[str, ...]
    collection_mode: str = "crossref"
    site_slug: str | None = None


JOURNALS: dict[str, JournalConfig] = {
    "pnas": JournalConfig(
        key="pnas",
        label="Proceedings of the National Academy of Sciences",
        issn="0027-8424",
        default_entry_url="https://www.pnas.org/loi/pnas",
        aliases=("pnas",),
    ),
    "nature-microbiology": JournalConfig(
        key="nature-microbiology",
        label="Nature Microbiology",
        issn="2058-5276",
        default_entry_url="https://www.nature.com/nmicrobiol/volumes/9",
        aliases=("nature-microbiology", "nmicrobiol"),
        collection_mode="nature-portfolio",
        site_slug="nmicrobiol",
    ),
    "nature": JournalConfig(
        key="nature",
        label="Nature",
        issn="0028-0836",
        default_entry_url="https://www.nature.com/nature/volumes/633",
        aliases=("nature",),
        collection_mode="nature-portfolio",
        site_slug="nature",
    ),
    "science": JournalConfig(
        key="science",
        label="Science",
        issn="0036-8075",
        default_entry_url="https://www.science.org/loi/science",
        aliases=("science",),
    ),
    "cell": JournalConfig(
        key="cell",
        label="Cell",
        issn="0092-8674",
        default_entry_url="https://www.cell.com/cell/home",
        aliases=("cell",),
    ),
}

ALIASES_TO_KEY = {
    alias: config.key
    for config in JOURNALS.values()
    for alias in config.aliases
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Collect article metadata for a specified volume or issue from PNAS, "
            "Nature, Nature Microbiology, Science, or Cell using Crossref."
        )
    )
    parser.add_argument(
        "--journal",
        help="Journal key: pnas, nature, nature-microbiology, science, or cell.",
    )
    parser.add_argument(
        "--entry-url",
        help="Optional supported publisher URL used to infer the journal and, when possible, volume/issue.",
    )
    parser.add_argument(
        "--volume",
        help="Target volume number. Required unless the entry URL already contains it.",
    )
    parser.add_argument(
        "--issue",
        help="Optional target issue number.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory that receives the JSON output.",
    )
    parser.add_argument(
        "--output-json",
        help="Optional explicit output JSON path.",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=DEFAULT_PAGE_SIZE,
        help=f"Crossref rows per page. Defaults to {DEFAULT_PAGE_SIZE}.",
    )
    parser.add_argument(
        "--page-limit",
        type=int,
        default=DEFAULT_PAGE_LIMIT,
        help=f"Maximum Crossref pages to scan. Defaults to {DEFAULT_PAGE_LIMIT}.",
    )
    parser.add_argument(
        "--mailto",
        help="Optional email passed to Crossref's polite pool.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite an existing JSON output file.",
    )
    args = parser.parse_args()

    if args.page_size < 20 or args.page_size > 1000:
        parser.error("--page-size must be between 20 and 1000.")
    if args.page_limit < 1:
        parser.error("--page-limit must be >= 1.")

    return args


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def to_int_or_none(value: str | None) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text.isdigit():
        return None
    return int(text)


def normalize_issue_token(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return str(int(text))
    return text.lower()


def normalize_journal_key(value: str | None) -> str | None:
    if value is None:
        return None
    return ALIASES_TO_KEY.get(value.strip().lower())


def infer_from_entry_url(entry_url: str) -> tuple[str, str | None, str | None]:
    url = entry_url.strip()

    match = NATURE_MICROBIOLOGY_URL_RE.fullmatch(url)
    if match:
        return "nature-microbiology", match.group("volume"), match.group("issue")

    match = NATURE_URL_RE.fullmatch(url)
    if match:
        return "nature", match.group("volume"), match.group("issue")

    match = PNAS_TOC_URL_RE.fullmatch(url)
    if match:
        return "pnas", match.group("volume"), match.group("issue")

    if PNAS_LOI_URL_RE.fullmatch(url):
        return "pnas", None, None

    match = SCIENCE_TOC_URL_RE.fullmatch(url)
    if match:
        return "science", match.group("volume"), match.group("issue")

    if SCIENCE_LOI_URL_RE.fullmatch(url):
        return "science", None, None

    if CELL_HOME_URL_RE.fullmatch(url):
        return "cell", None, None

    raise ValueError(
        "Unsupported entry URL. Use a supported Nature, Nature Microbiology, PNAS, Science, or Cell URL."
    )


def resolve_request(args: argparse.Namespace) -> tuple[JournalConfig, str, str | None, str | None]:
    journal_key = normalize_journal_key(args.journal)
    inferred_entry_url = None
    inferred_volume = None
    inferred_issue = None

    if args.entry_url:
        journal_key_from_url, inferred_volume, inferred_issue = infer_from_entry_url(args.entry_url)
        inferred_entry_url = args.entry_url.strip()
        if journal_key is None:
            journal_key = journal_key_from_url
        elif journal_key != journal_key_from_url:
            raise ValueError("The supplied --journal does not match --entry-url.")

    if journal_key is None:
        raise ValueError("Provide --journal or --entry-url so the journal can be identified.")

    volume = (args.volume or inferred_volume or "").strip()
    issue = (args.issue or inferred_issue or "").strip() or None
    if not volume:
        raise ValueError("Provide --volume or use an entry URL that includes the volume.")

    config = JOURNALS[journal_key]
    if inferred_entry_url:
        entry_url = inferred_entry_url
    elif config.collection_mode == "nature-portfolio":
        entry_url = build_nature_entry_url(config, volume, issue)
    else:
        entry_url = config.default_entry_url
    return config, volume, issue, entry_url


def build_request(url: str, *, accept: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "en-GB,en;q=0.9",
        },
    )


def fetch_json(url: str) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, 6):
        request = build_request(url, accept="application/json")
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = json.load(response)
            if not isinstance(payload, dict):
                raise RuntimeError("Crossref returned a non-object payload.")
            return payload
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            last_error = RuntimeError(
                f"Crossref HTTP {exc.code}: {normalize_space(body)[:400] or exc.reason}"
            )
            if exc.code in RETRYABLE_STATUS_CODES and attempt < 5:
                time.sleep(min(2 ** attempt, 10))
                continue
            raise last_error
        except urllib.error.URLError as exc:
            last_error = RuntimeError(f"Crossref network error: {exc.reason}")
            if attempt < 5:
                time.sleep(min(2 ** attempt, 10))
                continue
            raise last_error

    if last_error is not None:
        raise last_error
    raise RuntimeError("Crossref request failed without an error.")


def fetch_text(url: str) -> str:
    last_error: Exception | None = None
    for attempt in range(1, 6):
        request = build_request(
            url,
            accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read().decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")
            last_error = RuntimeError(
                f"HTTP {exc.code} while fetching HTML: {normalize_space(body)[:400] or exc.reason}"
            )
            if exc.code in RETRYABLE_STATUS_CODES and attempt < 5:
                time.sleep(min(2 ** attempt, 10))
                continue
            raise last_error
        except urllib.error.URLError as exc:
            last_error = RuntimeError(f"Network error while fetching HTML: {exc.reason}")
            if attempt < 5:
                time.sleep(min(2 ** attempt, 10))
                continue
            raise last_error

    if last_error is not None:
        raise last_error
    raise RuntimeError("HTML request failed without an error.")


def strip_tags(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value)
    return normalize_space(html.unescape(text))


def extract_meta_lists(raw_html: str) -> dict[str, list[str]]:
    meta: dict[str, list[str]] = {}
    for match in META_TAG_RE.finditer(raw_html):
        attrs: dict[str, str] = {}
        for attr_match in ATTR_RE.finditer(match.group("attrs")):
            value = attr_match.group(2)
            if value is None:
                value = attr_match.group(3)
            attrs[attr_match.group(1).lower()] = value or ""
        key = (attrs.get("name") or attrs.get("property") or "").lower()
        content = attrs.get("content")
        if key and content is not None:
            meta.setdefault(key, []).append(html.unescape(content))
    return meta


def first_meta_value(meta: dict[str, list[str]], *keys: str) -> str:
    for key in keys:
        values = meta.get(key.lower(), [])
        for value in values:
            normalized = normalize_space(value)
            if normalized:
                return normalized
    return ""


def all_meta_values(meta: dict[str, list[str]], *keys: str) -> list[str]:
    values: list[str] = []
    for key in keys:
        values.extend(meta.get(key.lower(), []))
    return dedupe_preserve_order([normalize_space(value) for value in values if normalize_space(value)])


def parse_doi_from_identifier(identifier: str) -> str:
    match = re.search(r"doi:(?P<doi>10\.[^\s]+)", identifier, re.I)
    if match:
        return match.group("doi")
    return identifier


def normalize_nature_date(value: str) -> str:
    text = normalize_space(value)
    if re.fullmatch(r"\d{4}/\d{2}/\d{2}", text):
        return text.replace("/", "-")
    if re.fullmatch(r"\d{4}/\d{2}", text):
        return text.replace("/", "-")
    return text


def build_nature_entry_url(config: JournalConfig, volume: str, issue: str | None) -> str:
    if not config.site_slug:
        return config.default_entry_url
    if issue:
        return f"https://www.nature.com/{config.site_slug}/volumes/{volume}/issues/{issue}"
    return f"https://www.nature.com/{config.site_slug}/volumes/{volume}"


def extract_nature_issue_urls(config: JournalConfig, volume: str, volume_html: str) -> list[str]:
    if not config.site_slug:
        return []
    pattern = re.compile(
        NATURE_ISSUE_LINK_RE_TEMPLATE.format(
            slug=re.escape(config.site_slug),
            volume=re.escape(volume),
        ),
        re.I,
    )
    issue_urls: list[str] = []
    for match in pattern.finditer(volume_html):
        full_url = f"https://www.nature.com{match.group('href')}"
        if full_url not in issue_urls:
            issue_urls.append(full_url)
    return issue_urls


def extract_nature_issue_candidates(issue_html: str) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for block in NATURE_ARTICLE_BLOCK_RE.findall(issue_html):
        href_match = NATURE_ARTICLE_HREF_RE.search(block)
        if not href_match:
            continue
        article_url = f"https://www.nature.com{href_match.group('href')}"
        if article_url in seen_urls:
            continue
        seen_urls.add(article_url)
        title_match = NATURE_ARTICLE_TITLE_RE.search(block)
        card_type_match = NATURE_ARTICLE_TYPE_RE.search(block)
        candidates.append(
            {
                "article_url": article_url,
                "title": strip_tags(title_match.group("title")) if title_match else "",
                "card_type": strip_tags(card_type_match.group("typ")) if card_type_match else "",
            }
        )
    return candidates


def is_nature_research_candidate(card_type: str) -> bool:
    normalized = normalize_space(card_type).lower()
    if not normalized:
        return True
    return normalized in NATURE_RESEARCH_CARD_TYPES


def is_nature_research_page(page_article_type: str, page_section: str) -> bool:
    article_type = normalize_space(page_article_type).lower()
    section = normalize_space(page_section).lower()
    if article_type:
        return article_type in NATURE_RESEARCH_PAGE_TYPES
    if section:
        return section in NATURE_RESEARCH_PAGE_SECTIONS
    return False


def extract_nature_abstract(article_html: str, meta: dict[str, list[str]]) -> str:
    match = NATURE_ABSTRACT_RE.search(article_html)
    if match:
        return strip_tags(match.group("abstract"))
    return first_meta_value(meta, "description", "dc.description")


def build_crossref_url(
    *,
    config: JournalConfig,
    cursor: str,
    page_size: int,
    mailto: str | None,
) -> str:
    params = {
        "rows": str(page_size),
        "cursor": cursor,
        "sort": "published",
        "order": "desc",
        "filter": "type:journal-article",
        "select": SELECT_FIELDS,
    }
    if mailto:
        params["mailto"] = mailto.strip()
    query = urllib.parse.urlencode(params)
    return f"{CROSSREF_BASE}/journals/{urllib.parse.quote(config.issn)}/works?{query}"


def strip_jats(abstract_jats: str | None) -> str:
    if not abstract_jats:
        return ""
    wrapped = f"<root>{abstract_jats}</root>"
    try:
        root = ET.fromstring(wrapped)
        text = "".join(root.itertext())
        return normalize_space(text)
    except ET.ParseError:
        text = re.sub(r"<[^>]+>", " ", abstract_jats)
        return normalize_space(html.unescape(text))


def pick_title(item: dict[str, Any]) -> str:
    titles = item.get("title") or []
    if isinstance(titles, list):
        for title in titles:
            if isinstance(title, str) and title.strip():
                return normalize_space(title)
    return ""


def pick_subtitle(item: dict[str, Any]) -> str:
    subtitles = item.get("subtitle") or []
    if isinstance(subtitles, list):
        for subtitle in subtitles:
            if isinstance(subtitle, str) and subtitle.strip():
                return normalize_space(subtitle)
    return ""


def date_from_parts(parts: list[int]) -> str:
    year = parts[0]
    month = parts[1] if len(parts) >= 2 else 1
    day = parts[2] if len(parts) >= 3 else 1
    if len(parts) >= 3:
        return f"{year:04d}-{month:02d}-{day:02d}"
    if len(parts) == 2:
        return f"{year:04d}-{month:02d}"
    return f"{year:04d}"


def pick_published_date(item: dict[str, Any]) -> str:
    for key in ("published-print", "published-online", "issued"):
        payload = item.get(key)
        if not isinstance(payload, dict):
            continue
        date_parts = payload.get("date-parts")
        if (
            isinstance(date_parts, list)
            and date_parts
            and isinstance(date_parts[0], list)
            and date_parts[0]
            and all(isinstance(part, int) for part in date_parts[0])
        ):
            return date_from_parts(date_parts[0])
    return ""


def extract_authors(item: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    authors_raw = item.get("author")
    authors: list[dict[str, Any]] = []
    display_parts: list[str] = []
    if not isinstance(authors_raw, list):
        return authors, ""

    for author in authors_raw:
        if not isinstance(author, dict):
            continue
        given = normalize_space(str(author.get("given", "")))
        family = normalize_space(str(author.get("family", "")))
        name = normalize_space(str(author.get("name", "")))
        if not name:
            name = normalize_space(" ".join(part for part in (given, family) if part))
        affiliations_raw = author.get("affiliation")
        affiliations: list[str] = []
        if isinstance(affiliations_raw, list):
            for affiliation in affiliations_raw:
                if not isinstance(affiliation, dict):
                    continue
                value = normalize_space(str(affiliation.get("name", "")))
                if value:
                    affiliations.append(value)

        if name:
            display_parts.append(name)
        authors.append(
            {
                "given": given,
                "family": family,
                "name": name,
                "sequence": str(author.get("sequence", "")),
                "orcid": str(author.get("ORCID", "")),
                "affiliations": affiliations,
            }
        )

    return authors, "; ".join(display_parts)


def dedupe_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def article_record_from_item(
    *,
    item: dict[str, Any],
    config: JournalConfig,
    target_volume: str,
    target_issue: str | None,
) -> dict[str, Any]:
    authors, author_display = extract_authors(item)
    subjects_raw = item.get("subject")
    subjects: list[str] = []
    if isinstance(subjects_raw, list):
        subjects = dedupe_preserve_order(
            [normalize_space(str(subject)) for subject in subjects_raw if str(subject).strip()]
        )

    published_date = pick_published_date(item)
    abstract_jats = item.get("abstract") if isinstance(item.get("abstract"), str) else ""
    abstract_text = strip_jats(abstract_jats)
    doi = str(item.get("DOI", "")).strip()
    journal_titles = item.get("container-title") or []
    journal_title = config.label
    if isinstance(journal_titles, list):
        for title in journal_titles:
            if isinstance(title, str) and title.strip():
                journal_title = normalize_space(title)
                break

    return {
        "source": "crossref",
        "journal_key": config.key,
        "journal": journal_title,
        "publisher": str(item.get("publisher", "") or ""),
        "volume": str(item.get("volume", "") or target_volume),
        "issue": str(item.get("issue", "") or target_issue or ""),
        "doi": doi,
        "doi_url": f"https://doi.org/{doi}" if doi else "",
        "article_url": str(item.get("URL", "") or ""),
        "title": pick_title(item),
        "subtitle": pick_subtitle(item),
        "type": str(item.get("type", "") or ""),
        "published_date": published_date,
        "published_year": published_date[:4] if published_date else "",
        "page": str(item.get("page", "") or ""),
        "article_number": str(item.get("article-number", "") or ""),
        "subjects": subjects,
        "abstract_jats": abstract_jats,
        "abstract_text": abstract_text,
        "authors": authors,
        "author_display": author_display,
    }


def nature_article_record(
    *,
    article_html: str,
    article_url: str,
    card_type: str,
    config: JournalConfig,
    target_volume: str,
    target_issue: str | None,
) -> dict[str, Any] | None:
    meta = extract_meta_lists(article_html)
    page_article_type = first_meta_value(meta, "citation_article_type")
    page_section = first_meta_value(meta, "prism.section", "dc.type")
    if not is_nature_research_page(page_article_type, page_section):
        return None

    doi = first_meta_value(meta, "citation_doi", "doi", "dc.identifier")
    doi = parse_doi_from_identifier(doi)
    title = first_meta_value(meta, "citation_title")
    if not title:
        title = first_meta_value(meta, "og:title")
    published_date = normalize_nature_date(
        first_meta_value(meta, "citation_publication_date", "citation_online_date")
    )
    authors_raw = all_meta_values(meta, "citation_author", "dc.creator")
    authors = [
        {
            "given": "",
            "family": "",
            "name": name,
            "sequence": "",
            "orcid": "",
            "affiliations": [],
        }
        for name in authors_raw
    ]
    author_display = "; ".join(author["name"] for author in authors if author["name"])
    first_page = first_meta_value(meta, "citation_firstpage")
    last_page = first_meta_value(meta, "citation_lastpage")
    page_value = first_page
    if first_page and last_page and last_page != first_page:
        page_value = f"{first_page}-{last_page}"

    return {
        "source": "nature.com",
        "journal_key": config.key,
        "journal": first_meta_value(meta, "citation_journal_title") or config.label,
        "publisher": "Springer Nature",
        "volume": first_meta_value(meta, "citation_volume") or target_volume,
        "issue": first_meta_value(meta, "citation_issue") or (target_issue or ""),
        "doi": doi,
        "doi_url": f"https://doi.org/{doi}" if doi else "",
        "article_url": article_url,
        "title": title,
        "subtitle": "",
        "type": page_article_type or card_type,
        "published_date": published_date,
        "published_year": published_date[:4] if published_date else "",
        "page": page_value,
        "article_number": "",
        "subjects": all_meta_values(meta, "dc.subject"),
        "abstract_jats": "",
        "abstract_text": extract_nature_abstract(article_html, meta),
        "authors": authors,
        "author_display": author_display,
        "citation_pdf_url": first_meta_value(meta, "citation_pdf_url"),
        "nature_card_type": card_type,
        "nature_page_article_type": page_article_type,
        "nature_page_section": page_section,
    }


def volume_matches(item: dict[str, Any], target_volume: str) -> bool:
    item_volume = str(item.get("volume", "") or "").strip()
    return item_volume == target_volume


def issue_matches(item: dict[str, Any], target_issue: str | None) -> bool:
    if target_issue is None:
        return True
    item_issue = normalize_issue_token(item.get("issue"))
    return item_issue == normalize_issue_token(target_issue)


def page_volume_range(items: list[dict[str, Any]]) -> tuple[int | None, int | None]:
    numeric_volumes = [
        number
        for number in (to_int_or_none(str(item.get("volume", "") or "")) for item in items)
        if number is not None
    ]
    if not numeric_volumes:
        return None, None
    return max(numeric_volumes), min(numeric_volumes)


def collect_nature_portfolio_articles(
    *,
    config: JournalConfig,
    target_volume: str,
    target_issue: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not config.site_slug:
        raise RuntimeError("Nature collection mode requires a site slug.")

    if target_issue:
        issue_urls = [build_nature_entry_url(config, target_volume, target_issue)]
    else:
        volume_url = build_nature_entry_url(config, target_volume, None)
        volume_html = fetch_text(volume_url)
        issue_urls = extract_nature_issue_urls(config, target_volume, volume_html)
        if not issue_urls:
            raise RuntimeError(
                f"No Nature issue URLs were discovered from volume page: {volume_url}"
            )

    articles: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    issue_cards_seen = 0
    skipped_non_research_cards = 0
    skipped_non_research_pages = 0

    for issue_url in issue_urls:
        issue_html = fetch_text(issue_url)
        candidates = extract_nature_issue_candidates(issue_html)
        issue_cards_seen += len(candidates)
        for candidate in candidates:
            article_url = candidate["article_url"]
            if article_url in seen_urls:
                continue
            seen_urls.add(article_url)

            if not is_nature_research_candidate(candidate["card_type"]):
                skipped_non_research_cards += 1
                continue

            article_html = fetch_text(article_url)
            record = nature_article_record(
                article_html=article_html,
                article_url=article_url,
                card_type=candidate["card_type"],
                config=config,
                target_volume=target_volume,
                target_issue=target_issue,
            )
            if record is None:
                skipped_non_research_pages += 1
                continue
            articles.append(record)
            time.sleep(DEFAULT_REQUEST_DELAY_SECONDS)

    summary = {
        "issues_scanned": len(issue_urls),
        "issue_cards_seen": issue_cards_seen,
        "matched_articles": len(articles),
        "skipped_non_research_cards": skipped_non_research_cards,
        "skipped_non_research_pages": skipped_non_research_pages,
        "collection_mode": "nature-portfolio",
    }
    return articles, summary


def collect_articles(
    *,
    config: JournalConfig,
    target_volume: str,
    target_issue: str | None,
    page_size: int,
    page_limit: int,
    mailto: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if config.collection_mode == "nature-portfolio":
        return collect_nature_portfolio_articles(
            config=config,
            target_volume=target_volume,
            target_issue=target_issue,
        )

    cursor = "*"
    target_volume_num = to_int_or_none(target_volume)
    matched: list[dict[str, Any]] = []
    seen_dois: set[str] = set()
    pages_scanned = 0
    records_scanned = 0
    found_target_volume = False
    stop_reason = "page_limit_reached"

    for _ in range(page_limit):
        url = build_crossref_url(
            config=config,
            cursor=cursor,
            page_size=page_size,
            mailto=mailto,
        )
        payload = fetch_json(url)
        message = payload.get("message")
        if not isinstance(message, dict):
            raise RuntimeError("Crossref response was missing the message payload.")
        items = message.get("items")
        if not isinstance(items, list):
            raise RuntimeError("Crossref response was missing the item list.")
        if not items:
            stop_reason = "crossref_exhausted"
            break

        pages_scanned += 1
        records_scanned += len(items)
        page_max_volume, page_min_volume = page_volume_range(items)

        if target_volume_num is not None and page_max_volume is not None and page_max_volume < target_volume_num:
            stop_reason = "passed_target_volume_without_match"
            break

        for item in items:
            if not isinstance(item, dict):
                continue
            if not volume_matches(item, target_volume):
                continue
            found_target_volume = True
            if not issue_matches(item, target_issue):
                continue

            doi = str(item.get("DOI", "") or "").strip().lower()
            dedupe_key = doi or json.dumps(item, sort_keys=True, ensure_ascii=False)
            if dedupe_key in seen_dois:
                continue
            seen_dois.add(dedupe_key)
            matched.append(
                article_record_from_item(
                    item=item,
                    config=config,
                    target_volume=target_volume,
                    target_issue=target_issue,
                )
            )

        if target_volume_num is not None and found_target_volume and page_min_volume is not None and page_min_volume < target_volume_num:
            stop_reason = "completed_target_volume_window"
            break

        next_cursor = message.get("next-cursor")
        if not isinstance(next_cursor, str) or not next_cursor:
            stop_reason = "crossref_missing_next_cursor"
            break
        cursor = next_cursor
        time.sleep(DEFAULT_REQUEST_DELAY_SECONDS)

    summary = {
        "pages_scanned": pages_scanned,
        "records_scanned": records_scanned,
        "matched_articles": len(matched),
        "found_target_volume": found_target_volume,
        "stop_reason": stop_reason,
        "collection_mode": "crossref",
    }
    return matched, summary


def build_output_path(
    *,
    output_dir: Path,
    config: JournalConfig,
    volume: str,
    issue: str | None,
) -> Path:
    stem = f"{config.key}_v{volume}"
    if issue:
        stem += f"_i{issue}"
    stem += "_articles.json"
    return output_dir / stem


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    args = parse_args()
    config, volume, issue, entry_url = resolve_request(args)
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = (
        Path(args.output_json).expanduser().resolve()
        if args.output_json
        else build_output_path(output_dir=output_dir, config=config, volume=volume, issue=issue)
    )

    if output_path.exists() and not args.overwrite:
        raise SystemExit(
            f"Output already exists: {output_path}. Re-run with --overwrite to replace it."
        )

    articles, scan_summary = collect_articles(
        config=config,
        target_volume=volume,
        target_issue=issue,
        page_size=args.page_size,
        page_limit=args.page_limit,
        mailto=args.mailto,
    )

    if not articles:
        raise SystemExit(
            "No matching articles were found for the requested volume/issue. "
            "Check the identifiers or increase --page-limit."
        )

    payload: dict[str, Any] = {
        "generated_at_utc": utc_now(),
        "generator": {
            "name": "collect_journal_issue_articles.py",
            "source": "crossref",
        },
        "input": {
            "journal_key": config.key,
            "entry_url": entry_url,
            "volume": volume,
            "issue": issue or "",
            "page_size": args.page_size,
            "page_limit": args.page_limit,
            "mailto": args.mailto or "",
        },
        "journal": {
            "key": config.key,
            "label": config.label,
            "issn": config.issn,
        },
        "summary": scan_summary,
        "articles": articles,
    }
    write_json(output_path, payload)

    print(f"Journal: {config.label}")
    print(f"Volume: {volume}")
    if issue:
        print(f"Issue: {issue}")
    print(f"Matched articles: {len(articles)}")
    if "pages_scanned" in scan_summary:
        print(f"Pages scanned: {scan_summary['pages_scanned']}")
    if "issues_scanned" in scan_summary:
        print(f"Issues scanned: {scan_summary['issues_scanned']}")
    if "skipped_non_research_cards" in scan_summary:
        print(f"Skipped non-research cards: {scan_summary['skipped_non_research_cards']}")
    if "skipped_non_research_pages" in scan_summary:
        print(f"Skipped non-research pages: {scan_summary['skipped_non_research_pages']}")
    print(f"Output JSON: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
