#!/usr/bin/env python3
"""
clean_epub.py
Part of ebook2audiobook tools

Sanitizes existing EPUB books:
- Strips image tags and binary image assets to eliminate non-narrative TTS noise
- Removes orphan page numbers, roman numerals, and broken formatting
- Detects non-narrative sections (Appendices, References, Notes, Index, etc.)
  and prompts interactively (or via CLI flags) to remove them from the audiobook.
"""

import os
import sys
import re
import argparse
from pathlib import Path
from bs4 import BeautifulSoup
import ebooklib
from ebooklib import epub


SECTION_PATTERNS = [
    ("appendix", re.compile(r'\b(appendix(\s+[a-z0-9]+|\s*:.*)?)\b', re.IGNORECASE)),
    ("references", re.compile(r'\b(references|bibliography|sources|works\s+cited)\b', re.IGNORECASE)),
    ("notes", re.compile(r'\b(notes|endnotes|chapter\s+notes)\b', re.IGNORECASE)),
    ("index", re.compile(r'\b(index)\b', re.IGNORECASE)),
    ("acknowledgments", re.compile(r'\b(acknowledgments|acknowledgements)\b', re.IGNORECASE)),
    ("author", re.compile(r'\b(about\s+the\s+author|author\s+bio|author\'s\s+biography)\b', re.IGNORECASE)),
    ("copyright", re.compile(r'\b(copyright\s+page|legal\s+notice)\b', re.IGNORECASE)),
    ("toc", re.compile(r'\b(table\s+of\s+contents|contents)\b', re.IGNORECASE)),
    ("promo", re.compile(r'\b(enter\s+the\s+sf\s+gateway|gateway\s+introduction|promotional|advertisement|other\s+books\s+by)\b', re.IGNORECASE)),
]


def is_orphan_number(text):
    """Check if a text chunk is solely a page number or roman numeral."""
    stripped = text.strip()
    if re.fullmatch(r'\d{1,4}', stripped):
        return True
    if re.fullmatch(r'[ivxlcdmIVXLCDM]{1,8}', stripped):
        return True
    if re.fullmatch(r'[-—\s]*\d{1,4}[-—\s]*', stripped):
        return True
    return False


def get_doc_title_and_text(doc):
    """Extract a readable title and plain text word count from an EpubHtml doc."""
    soup = BeautifulSoup(doc.get_content(), "html.parser")
    title = ""

    # Check title tag
    title_tag = soup.find("title")
    if title_tag and title_tag.get_text(strip=True):
        title = title_tag.get_text(strip=True)

    # Check first h1 / h2 if title tag is generic or missing
    if not title or title.lower() in ("untitled", "index", "chapter", "body"):
        for h in soup.find_all(["h1", "h2", "h3"]):
            t = h.get_text(strip=True)
            if t:
                title = t
                break

    # If still empty, check first paragraph
    if not title:
        p = soup.find("p")
        if p:
            title = p.get_text(strip=True)[:50]

    if not title:
        title = doc.get_name()

    text = soup.get_text(separator=" ", strip=True)
    word_count = len(text.split())
    return title, text, word_count


def clean_html_content(content_bytes, strip_images=True):
    """Clean the HTML markup of an individual chapter document."""
    soup = BeautifulSoup(content_bytes, "html.parser")

    # 1. Strip images if requested
    if strip_images:
        for tag_name in ["img", "image", "svg", "figure", "picture"]:
            for el in soup.find_all(tag_name):
                el.decompose()

    # 2. Strip page-number spans and divs
    for el in soup.find_all(class_=re.compile(r'(page|pagenum|pagebreak|folio)', re.I)):
        el.decompose()

    # 3. Strip epub:type="pagebreak"
    for el in soup.find_all(attrs={"epub:type": re.compile(r'pagebreak', re.I)}):
        el.decompose()

    # 4. Clean orphan page numbers in paragraphs
    for p in soup.find_all(["p", "div"]):
        t = p.get_text(strip=True)
        if is_orphan_number(t):
            p.decompose()

    # 5. Remove empty paragraphs
    for p in soup.find_all("p"):
        if not p.get_text(strip=True) and not p.find_all():
            p.decompose()

    return soup.encode(formatter="html5")


def identify_matching_section(title, text_preview):
    """Check if title or text matches known non-narrative section types."""
    combined = f"{title} {text_preview[:200]}".strip()
    for sec_type, pattern in SECTION_PATTERNS:
        if pattern.search(title) or (len(title) < 40 and pattern.search(combined)):
            return sec_type
    return None


def clean_epub_file(input_epub, output_epub, drop_flags=None, strip_images=True, interactive=True):
    """Load, sanitize, filter, and re-export an EPUB file."""
    if drop_flags is None:
        drop_flags = {}

    print(f"\n[1/4] Reading EPUB: {input_epub}")
    book = epub.read_epub(str(input_epub))

    spine_ids = [item[0] for item in book.spine]
    doc_items = [item for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT) if item.id in spine_ids]

    print(f"      Found {len(doc_items)} document items in EPUB spine.")

    # 2. Inspect sections
    print("[2/4] Analyzing chapters and sections...")
    docs_to_keep = []
    dropped_count = 0

    for idx, doc in enumerate(doc_items):
        title, text_preview, word_count = get_doc_title_and_text(doc)
        matched_sec = identify_matching_section(title, text_preview)

        should_drop = False

        if word_count == 0 and drop_flags.get("empty", False):
            should_drop = True
            print(f"[-] Dropping empty document '{doc.id}' (0 words)")
        elif matched_sec:
            # Check explicit CLI flags
            if drop_flags.get(matched_sec, False):
                should_drop = True
                print(f"[-] Dropping '{title}' (~{word_count} words) via --drop-{matched_sec}")
            elif interactive and sys.stdin.isatty():
                ans = input(
                    f"\n[?] Section detected: '{title}' (~{word_count} words, detected as: {matched_sec}).\n"
                    f"    Exclude from audiobook? [y/N]: "
                ).strip().lower()
                if ans in ("y", "yes"):
                    should_drop = True

        if should_drop:
            dropped_count += 1
        else:
            docs_to_keep.append(doc)

    print(f"      Retained {len(docs_to_keep)} sections (dropped {dropped_count}).")

    # 3. Clean document contents
    print(f"[3/4] Sanitizing text layer (stripping images={strip_images}, cleaning page numbers)...")
    retained_ids = set()
    for doc in docs_to_keep:
        cleaned_content = clean_html_content(doc.get_content(), strip_images=strip_images)
        doc.set_content(cleaned_content)
        retained_ids.add(doc.id)

    # 4. Filter spine to only keep selected docs (and nav if present)
    new_spine = []
    for item_id, linear in book.spine:
        if item_id in retained_ids or item_id == 'nav':
            new_spine.append((item_id, linear))
    book.spine = new_spine

    # 5. Drop image assets from container if strip_images is enabled
    if strip_images:
        images_removed = 0
        all_items = list(book.get_items())
        for item in all_items:
            if item.get_type() == ebooklib.ITEM_IMAGE:
                # Remove from book items
                try:
                    book.items.remove(item)
                    images_removed += 1
                except (ValueError, KeyError):
                    pass
        if images_removed > 0:
            print(f"      Removed {images_removed} image assets from EPUB container.")

    # 6. Write output EPUB
    print(f"[4/4] Writing sanitized EPUB to: {output_epub}")
    epub.write_epub(str(output_epub), book)
    print("\n[DONE] Sanitization complete!")
    print(f"       Cleaned file ready: {output_epub}")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Cleanse an EPUB file: remove images, page numbers, and interactively exclude appendices/references."
    )
    parser.add_argument("input_epub", help="Path to input EPUB file")
    parser.add_argument("-o", "--output-epub", help="Path to output cleaned EPUB (default: <input>_cleaned.epub)")
    parser.add_argument("--drop-appendix", action="store_true", help="Exclude Appendix sections")
    parser.add_argument("--drop-references", action="store_true", help="Exclude References/Bibliography sections")
    parser.add_argument("--drop-notes", action="store_true", help="Exclude Notes/Endnotes sections")
    parser.add_argument("--drop-index", action="store_true", help="Exclude Index sections")
    parser.add_argument("--drop-acknowledgments", action="store_true", help="Exclude Acknowledgments")
    parser.add_argument("--drop-author", action="store_true", help="Exclude About the Author / Biography")
    parser.add_argument("--drop-toc", action="store_true", help="Exclude Table of Contents page")
    parser.add_argument("--drop-promo", action="store_true", help="Exclude Promotional publisher blurbs / ads")
    parser.add_argument("--drop-copyright", action="store_true", help="Exclude Copyright/Legal front matter")
    parser.add_argument("--drop-empty", action="store_true", default=True, help="Drop 0-word empty spine items (default: True)")
    parser.add_argument("--keep-images", action="store_true", help="Keep image references and assets (default: stripped)")
    parser.add_argument("--no-interactive", action="store_true", help="Disable interactive terminal prompts")

    args = parser.parse_args()

    input_path = Path(args.input_epub).resolve()
    if not input_path.exists():
        print(f"Error: Input file does not exist: {input_path}")
        sys.exit(1)

    stem = input_path.stem
    parent = input_path.parent
    output_path = Path(args.output_epub).resolve() if args.output_epub else parent / f"{stem}_cleaned.epub"

    drop_flags = {
        "appendix": args.drop_appendix,
        "references": args.drop_references,
        "notes": args.drop_notes,
        "index": args.drop_index,
        "acknowledgments": args.drop_acknowledgments,
        "author": args.drop_author,
        "toc": args.drop_toc,
        "promo": args.drop_promo,
        "copyright": args.drop_copyright,
        "empty": args.drop_empty,
    }

    clean_epub_file(
        input_epub=input_path,
        output_epub=output_path,
        drop_flags=drop_flags,
        strip_images=not args.keep_images,
        interactive=not args.no_interactive
    )


if __name__ == "__main__":
    main()
