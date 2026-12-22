"""Text blocks of a changelog, release-notes, status or product page (ADR 0011).

Feeds (RSS / Atom) are preferred: they carry only the entries. For HTML, menus,
footers, cookie banners and testimonials are dropped, because they change
without the product changing.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from ingestion.browser import FetchError, fetch_html

MAX_BLOCKS = 400
_MAX_BLOCK_CHARS = 600
_MIN_BLOCK_CHARS = 15
_MIN_PAGE_BLOCKS = 3

_TEXT_TAGS = ["h1", "h2", "h3", "h4", "h5", "p", "li", "td", "dt", "dd"]
_DROP_TAGS = ["script", "style", "noscript", "template", "svg", "nav", "header", "footer", "aside", "form",
              "blockquote", "iframe", "button"]
_DROP_NAMES = re.compile(r"cookie|consent|gdpr|testimonial|carousel|banner|newsletter|breadcrumb", re.IGNORECASE)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
# Dates and "3 days ago" move on their own.
_VOLATILE = re.compile(
    rf"\b(?:\d+\s+(?:second|minute|hour|day|week|month|year)s?\s+ago|yesterday|today"
    rf"|{_MONTH}\.?\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}\s+{_MONTH}\.?\s+\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}})\b",
    re.IGNORECASE,
)


def _clean(texts: list[str]) -> list[str]:
    blocks: dict[str, None] = {}
    for text in texts:
        text = re.sub(r"\s+", " ", _VOLATILE.sub(" ", text)).strip(" ·|-–—,:")
        if len(text) >= _MIN_BLOCK_CHARS and any(c.isalpha() for c in text):
            blocks[text[:_MAX_BLOCK_CHARS]] = None
    return list(blocks)[:MAX_BLOCKS]


def _is_feed(text: str) -> bool:
    return bool(re.search(r"<(?:rss|feed|rdf:RDF)[\s>]", text[:1000], re.IGNORECASE))


def _feed_blocks(text: str) -> list[str]:
    # A DTD is where entity-expansion attacks live, and no feed needs one.
    if "<!DOCTYPE" in text[:2000].upper() or "<!ENTITY" in text.upper():
        return []
    try:
        root = ET.fromstring(text.strip().encode("utf-8"))
    except ET.ParseError:
        return []
    texts = []
    for entry in root.iter():
        if entry.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        parts = {child.tag.rsplit("}", 1)[-1]: "".join(child.itertext()) for child in entry}
        body = parts.get("description") or parts.get("summary") or parts.get("content") or ""
        texts.append(f"{parts.get('title', '')}: {BeautifulSoup(body, 'html.parser').get_text(' ')}")
    return _clean(texts)


def extract_blocks(text: str) -> list[str]:
    """Distinct text blocks of a page or feed, in order, without what changes by itself."""
    if _is_feed(text):
        return _feed_blocks(text)
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(_DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all(lambda t: t.name not in ("html", "body", "main")):
        if tag.attrs and _DROP_NAMES.search(" ".join([*tag.get("class", []), str(tag.get("id") or "")])):
            tag.decompose()
    # Only the innermost text element: a list item holding paragraphs would repeat them.
    return _clean([t.get_text(" ") for t in soup.find_all(_TEXT_TAGS) if not t.find(_TEXT_TAGS)])


def fetch_blocks(url: str) -> list[str]:
    """Fetch a page and return its text blocks.

    Raises:
        FetchError: The page could not be fetched, was blocked, or has no readable text.
    """
    return extract_blocks(fetch_html(url, lambda html: len(extract_blocks(html)) >= _MIN_PAGE_BLOCKS).html)


__all__ = ["FetchError", "extract_blocks", "fetch_blocks"]
