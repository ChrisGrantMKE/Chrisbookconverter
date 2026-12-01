# ebook2audiobook — Agent Rules & Hardware Guardrails

Full historical reference: `C:\code\Scripts\docs\EBOOK2AUDIOBOOK_GUIDE.md`

## 1. Hardware & Environment (DO NOT MODIFY WITHOUT CARE)
- **GPU:** NVIDIA GeForce GTX 1070 (Pascal `sm_61`, **8 GB VRAM**, 32 GB system RAM).
- **CUDA 11.8 Lock (`cu118`):** NEVER upgrade PyTorch to CUDA 12/13 (Pascal `sm_61` support was dropped). Keep `python_env` pinned to `torch==2.7.1 torchvision==0.22.1 torchaudio==2.7.1` from `https://download.pytorch.org/whl/cu118`.
- **Python Runtime:** Always execute via `.\ebook2audiobook.cmd` or `.\python_env\python.exe` (Python 3.12.13), never system Python 3.14.
- **`app.py` Patches:** Preserve the startup venv/version check bypass (`if False: pass`) and `--output_dir` auto-creation in `app.py`.

## 2. Headless CLI Rules
- **Always pass `--device cuda`:** In `--headless` mode, `ebook2audiobook` defaults to CPU unless `--device cuda` is explicitly specified on the command line.
- **User Preference:** When kicking off multi-hour conversions, give the user the exact PowerShell command to run in their own visible terminal window (or confirm before backgrounding), and always include `--device cuda` and `--output_format m4b`.
- **Resuming Sessions:** Headless runs require `--session <UUID>` with identical flags to resume; changing `--device` invalidates block hashes.

## 3. Custom Pipeline Defaults (`ChrisGrantMKE/Chrisbookconverter`)
- **Preprocessors:** Use `.\clean_epub.cmd` (`tools/clean_epub.py`) for EPUBs and `.\pdf2epub.cmd` (`tools/pdf_to_epub.py`) for OCR PDFs. When calling Calibre `ebook-convert.exe` directly, always pass `--smarten-punctuation --flow-size 1000 --page-breaks-before "//*[local-name()='h1' or local-name()='h2' or local-name()='h3']"`.
- **Output Standard:** 64 kbps mono AAC `.m4b` (`default_output_bitrate = '64k'`), delivered automatically to `audiobooks\Complete\<Title>\` with companion `.epub` and `cover.jpg` (scraped via Open Library / Google Books if missing), followed by automatic `tmp\` FLAC cache cleanup.
- **Server Target:** `\\CHRISGRANTS\files\Media\Books\Audiobooks\<Category>\<Title>\`.
