#!/usr/bin/env python3
"""
pdf_to_epub.py
Part of ebook2audiobook tools

Extracts text from OCR'd PDFs, sanitizes common OCR/PDF artifacts
(broken line wraps, running headers/footers, orphan page numbers, roman numerals),
interactively prompts to drop appendices/references, formats clean Markdown headers,
and packages into an e2a-optimized EPUB via Calibre.
"""

import os
import sys
import re
import shutil
import argparse
import subprocess
from collections import Counter
from pathlib import Path


def find_calibre():
    """Find ebook-convert in system PATH or standard install locations."""
    which_cmd = shutil.which("ebook-convert")
    if which_cmd:
        return which_cmd

    common_paths = [
        r"C:\Program Files\Calibre2\ebook-convert.exe",
        r"C:\Program Files (x86)\Calibre2\ebook-convert.exe",
        "/usr/bin/ebook-convert",
        "/usr/local/bin/ebook-convert",
        "/Applications/calibre.app/Contents/MacOS/ebook-convert",
    ]
    for p in common_paths:
        if os.path.exists(p):
            return p
    return None


def extract_pages_fitz(pdf_path):
    """Extract page text using PyMuPDF (fitz)."""
    import fitz
    doc = fitz.open(pdf_path)
    pages = []
    for page in doc:
        pages.append(page.get_text("text"))
    doc.close()
    return pages


def extract_pages_pdfplumber(pdf_path):
    """Extract page text using pdfplumber."""
    import pdfplumber
    pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            pages.append(text or "")
    return pages


def extract_pages(pdf_path):
    """Extract text from PDF pages with library fallback."""
    try:
        import fitz
        print("[1/4] Extracting text using PyMuPDF...")
        return extract_pages_fitz(pdf_path)
    except ImportError:
        pass

    try:
        import pdfplumber
        print("[1/4] PyMuPDF not found. Extracting text using pdfplumber...")
        return extract_pages_pdfplumber(pdf_path)
    except ImportError:
        pass

    raise RuntimeError(
        "Neither 'PyMuPDF' (fitz) nor 'pdfplumber' is installed. "
        "Please run: pip install PyMuPDF or pip install pdfplumber"
    )


def detect_running_headers_footers(pages, threshold=0.25):
    """Detect repetitive header and footer lines that occur across many pages."""
    top_lines = []
    bottom_lines = []

    for page in pages:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        if len(lines) >= 3:
            top_lines.extend(lines[:2])
            bottom_lines.extend(lines[-2:])

    total_pages = max(1, len(pages))
    cutoff = total_pages * threshold

    top_counts = Counter(top_lines)
    bottom_counts = Counter(bottom_lines)

    repetitive = set()
    for text, count in top_counts.items():
        # Don't treat common short chapter words as headers
        if count >= cutoff and len(text) > 3 and not re.match(r'^(chapter|part)\s+\d+', text, re.I):
            repetitive.add(text)

    for text, count in bottom_counts.items():
        if count >= cutoff and len(text) > 3 and not re.match(r'^(chapter|part)\s+\d+', text, re.I):
            repetitive.add(text)

    return repetitive


def is_orphan_page_number(line):
    """Check if a line is just a standalone page number or roman numeral."""
    stripped = line.strip()
    # Matches arabic digits (e.g. 1, 42, 350)
    if re.fullmatch(r'\d{1,4}', stripped):
        return True
    # Matches roman numerals (e.g. i, iv, viii, xiv, lx)
    if re.fullmatch(r'[ivxlcdmIVXLCDM]{1,8}', stripped):
        return True
    # Matches "- 42 -" or "Page 42"
    if re.fullmatch(r'[-—\s]*\d{1,4}[-—\s]*', stripped):
        return True
    if re.fullmatch(r'page\s+\d{1,4}', stripped, re.I):
        return True
    return False


def clean_page_text(pages, repetitive_headers):
    """Clean pages, strip page numbers, repetitive headers, and fix hyphenation."""
    cleaned_pages = []

    for page in pages:
        raw_lines = page.splitlines()
        filtered_lines = []

        for i, line in enumerate(raw_lines):
            stripped = line.strip()
            if not stripped:
                filtered_lines.append("")
                continue

            # Remove known repetitive running header/footer
            if stripped in repetitive_headers:
                continue

            # Remove orphan page number if near top or bottom of page
            is_edge = (i < 3) or (i >= len(raw_lines) - 3)
            if is_edge and is_orphan_page_number(stripped):
                continue

            filtered_lines.append(line)

        page_text = "\n".join(filtered_lines)

        # De-hyphenate broken words across line wraps: e.g. "com-\nputer" -> "computer"
        page_text = re.sub(r'(\b[A-Za-z]+)-\s*\n\s*([A-Za-z]+\b)', r'\1\2', page_text)

        cleaned_pages.append(page_text)

    full_text = "\n\n".join(cleaned_pages)
    return full_text


def format_chapter_headings(text):
    """Detect and format chapter headings into Markdown # headers for Calibre splitting."""
    lines = text.splitlines()
    formatted_lines = []

    chapter_pattern = re.compile(
        r'^(chapter\s+([0-9]+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty).*)$',
        re.IGNORECASE
    )
    part_pattern = re.compile(
        r'^(part\s+([0-9]+|[ivxlcdm]+|one|two|three|four|five|six|seven|eight|nine|ten).*)$',
        re.IGNORECASE
    )
    front_matter_pattern = re.compile(
        r'^(prologue|epilogue|foreword|introduction|preface|acknowledgments|acknowledgements|author\'s\s+note)$',
        re.IGNORECASE
    )

    for i, line in enumerate(lines):
        stripped = line.strip()
        prev_empty = (i == 0 or not lines[i-1].strip())
        next_empty = (i == len(lines) - 1 or not lines[i+1].strip())

        # Already a markdown header
        if stripped.startswith("#"):
            formatted_lines.append(line)
            continue

        if prev_empty and (chapter_pattern.match(stripped) or part_pattern.match(stripped) or front_matter_pattern.match(stripped)):
            formatted_lines.append(f"# {stripped}")
        else:
            formatted_lines.append(line)

    return "\n".join(formatted_lines)


SECTION_PATTERNS = [
    ("Appendix", re.compile(r'^(#+\s+)?(appendix(\s+[a-z0-9]+|\s*:.*)?)$', re.IGNORECASE)),
    ("References / Bibliography", re.compile(r'^(#+\s+)?(references|bibliography|sources|works\s+cited)$', re.IGNORECASE)),
    ("Notes / Endnotes", re.compile(r'^(#+\s+)?(notes|endnotes|chapter\s+notes)$', re.IGNORECASE)),
    ("Index", re.compile(r'^(#+\s+)?(index)$', re.IGNORECASE)),
    ("About the Author", re.compile(r'^(#+\s+)?(about\s+the\s+author|author\s+biography)$', re.IGNORECASE)),
]


def prompt_section_removal(text, interactive=True, drop_flags=None):
    """Identify sections like Appendix or References and prompt to remove them."""
    if drop_flags is None:
        drop_flags = {}

    lines = text.splitlines()
    sections_found = []

    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        for sec_name, pattern in SECTION_PATTERNS:
            if pattern.match(stripped):
                sections_found.append((sec_name, i, stripped))

    if not sections_found:
        return text

    lines_to_exclude = set()

    for sec_name, line_idx, raw_title in sections_found:
        # Determine end of section: until next major heading or end of file
        end_idx = len(lines)
        for next_i in range(line_idx + 1, len(lines)):
            if lines[next_i].strip().startswith("# "):
                end_idx = next_i
                break

        line_count = end_idx - line_idx
        should_drop = False

        # Check explicit CLI flags first
        flag_key = sec_name.lower().split()[0]
        if drop_flags.get(flag_key, False):
            should_drop = True
            print(f"[-] Dropping section '{raw_title}' ({line_count} lines) via flag --drop-{flag_key}")
        elif interactive and sys.stdin.isatty():
            choice = input(f"\n[?] Found section '{raw_title}' ({line_count} lines, ~{line_count // 30} pages).\n    Exclude from audiobook? [y/N]: ").strip().lower()
            if choice in ("y", "yes"):
                should_drop = True

        if should_drop:
            for k in range(line_idx, end_idx):
                lines_to_exclude.add(k)

    result_lines = [l for idx, l in enumerate(lines) if idx not in lines_to_exclude]
    return "\n".join(result_lines)


def convert_md_to_epub(md_path, epub_path, title=None, author=None, calibre_path=None):
    """Invoke Calibre's ebook-convert with e2a-compatible arguments."""
    calibre_bin = calibre_path or find_calibre()
    if not calibre_bin:
        print("[!] Warning: Calibre 'ebook-convert' was not found on your system.")
        print(f"    Your cleaned Markdown was saved to: {md_path}")
        print("    Install Calibre from https://calibre-ebook.com/download to compile to EPUB.")
        return False

    cmd = [
        calibre_bin,
        str(md_path),
        str(epub_path),
        "--smarten-punctuation",
        "--flow-size", "1000",
        "--page-breaks-before", "//*[local-name()='h1' or local-name()='h2' or local-name()='h3']",
    ]

    if title:
        cmd.extend(["--title", title])
    if author:
        cmd.extend(["--authors", author])

    print(f"\n[3/4] Compiling to EPUB via Calibre...")
    print(f"      Command: {' '.join(cmd)}")
    
    try:
        res = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="ignore")
        print("[4/4] EPUB compilation successful!")
        return True
    except subprocess.CalledProcessError as e:
        print(f"[!] Calibre conversion error:\n{e.stdout}")
        return False


def main():
    parser = argparse.ArgumentParser(
        description="Extract and sanitize OCR'd PDF into clean Markdown and e2a-ready EPUB."
    )
    parser.add_argument("input_pdf", help="Path to input OCR'd PDF file")
    parser.add_argument("-o", "--output-epub", help="Path to output EPUB file (default: <input>.epub)")
    parser.add_argument("-m", "--output-md", help="Path to intermediate cleaned Markdown file")
    parser.add_argument("-t", "--title", help="Ebook title for metadata")
    parser.add_argument("-a", "--author", help="Ebook author for metadata")
    parser.add_argument("--drop-appendix", action="store_true", help="Automatically exclude Appendix sections")
    parser.add_argument("--drop-references", action="store_true", help="Automatically exclude References/Bibliography")
    parser.add_argument("--drop-notes", action="store_true", help="Automatically exclude Notes/Endnotes")
    parser.add_argument("--drop-index", action="store_true", help="Automatically exclude Index")
    parser.add_argument("--no-interactive", action="store_true", help="Disable interactive terminal prompts")
    parser.add_argument("--no-epub", action="store_true", help="Skip Calibre EPUB compilation, output Markdown only")
    parser.add_argument("--calibre-path", help="Path to Calibre ebook-convert executable")

    args = parser.parse_args()

    input_path = Path(args.input_pdf).resolve()
    if not input_path.exists():
        print(f"Error: Input file does not exist: {input_path}")
        sys.exit(1)

    stem = input_path.stem
    parent = input_path.parent

    md_output = Path(args.output_md).resolve() if args.output_md else parent / f"{stem}_cleaned.md"
    epub_output = Path(args.output_epub).resolve() if args.output_epub else parent / f"{stem}.epub"

    print(f"==================================================")
    print(f"  OCR PDF -> Clean EPUB Converter")
    print(f"  Input PDF:  {input_path}")
    print(f"  Output MD:  {md_output}")
    if not args.no_epub:
        print(f"  Output EPUB:{epub_output}")
    print(f"==================================================")

    # 1. Extract pages
    pages = extract_pages(str(input_path))
    print(f"    Extracted {len(pages)} pages.")

    # 2. Detect running headers & footers
    repetitive = detect_running_headers_footers(pages)
    if repetitive:
        print(f"    Detected {len(repetitive)} repeated running header/footer patterns to strip.")

    # 3. Clean page text & hyphenation
    print("[2/4] Cleaning text layer (hyphenation, page numbers, formatting)...")
    cleaned_text = clean_page_text(pages, repetitive)

    # 4. Format chapter headings
    cleaned_text = format_chapter_headings(cleaned_text)

    # 5. Prompt for section exclusions
    drop_flags = {
        "appendix": args.drop_appendix,
        "references": args.drop_references,
        "notes": args.drop_notes,
        "index": args.drop_index,
    }
    interactive = not args.no_interactive
    cleaned_text = prompt_section_removal(cleaned_text, interactive=interactive, drop_flags=drop_flags)

    # 6. Save Markdown
    with open(md_output, "w", encoding="utf-8") as f:
        f.write(cleaned_text)
    print(f"    Cleaned Markdown saved to: {md_output}")

    # 7. Convert to EPUB
    if not args.no_epub:
        success = convert_md_to_epub(
            md_output,
            epub_output,
            title=args.title or stem.replace("_", " "),
            author=args.author,
            calibre_path=args.calibre_path
        )
        if success:
            print(f"\n[DONE] Ready for ebook2audiobook:")
            print(f"       .\\ebook2audiobook.cmd --headless --device CUDA --ebook \"{epub_output}\"")


if __name__ == "__main__":
    main()
