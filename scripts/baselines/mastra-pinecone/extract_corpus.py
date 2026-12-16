#!/usr/bin/env python3
"""Raw-only local text extraction (pdftotext + tesseract OCR) for the 9,832 Paper Trail files.

Reads the exact 9,832 manifest paths from docs/data/documents.json and writes plain-text
extractions preserving the exact raw folder tree under runs/mastra-workspace-text/<path>.txt.
Zero manual categorization, zero schema hand-authoring, zero metadata edits.

Resumable: skips any destination file that already exists (unless --force).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
MANIFEST = ROOT / "docs" / "data" / "documents.json"
LIB_DIR = ROOT / "library"
DEFAULT_OUT = ROOT / "runs" / "mastra-workspace-text"


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = False
        elif tag in ("p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def extract_html(src: Path) -> str:
    raw = src.read_text(encoding="utf-8", errors="replace")
    p = _HTMLText()
    p.feed(raw)
    return "".join(p.parts).strip()


def run_cmd(cmd: list[str], timeout: int = 180) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return -1, ""


def ocr_image(img_path: Path, timeout: int = 90) -> str:
    _, txt = run_cmd(["tesseract", str(img_path), "stdout", "--psm", "3", "-l", "eng"], timeout=timeout)
    return txt.strip()


def ocr_pdf(src: Path, max_pages: int = 120) -> str:
    with tempfile.TemporaryDirectory(prefix="pt_ocr_") as td:
        prefix = Path(td) / "page"
        rc, _ = run_cmd(
            ["pdftoppm", "-r", "150", "-png", "-f", "1", "-l", str(max_pages), str(src), str(prefix)],
            timeout=300,
        )
        if rc != 0:
            return ""
        pages = sorted(Path(td).glob("page-*.png"))
        out = []
        for idx, p in enumerate(pages, 1):
            t = ocr_image(p, timeout=60)
            if t:
                out.append(f"--- Page {idx} ---\n{t}")
        return "\n\n".join(out)


def extract_one(rel_path: str, out_dir: Path, force: bool, do_ocr: bool) -> tuple[str, str, int]:
    src = LIB_DIR / rel_path
    dst = out_dir / f"{rel_path}.txt"
    if not force and dst.exists():
        return rel_path, "cached", dst.stat().st_size

    ext = src.suffix.lower()
    method = "unknown"
    text = ""

    if ext == ".pdf":
        rc, txt = run_cmd(["pdftotext", "-layout", str(src), "-"], timeout=120)
        non_ws = len("".join(txt.split()))
        if rc == 0 and non_ws >= 40:
            text = txt.strip()
            method = "pdftotext"
        elif do_ocr:
            text = ocr_pdf(src)
            method = "pdf_ocr" if text else "pdf_empty"
        else:
            text = txt.strip()
            method = "pdftotext_sparse"
    elif ext in (".jpg", ".jpeg", ".tif", ".tiff", ".png"):
        if do_ocr:
            text = ocr_image(src)
            method = "img_ocr" if text else "img_empty"
        else:
            method = "img_skipped"
    elif ext in (".htm", ".html"):
        text = extract_html(src)
        method = "html"
    else:
        text = src.read_text(encoding="utf-8", errors="replace")
        method = "raw"

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".txt.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, dst)
    return rel_path, method, len(text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-ocr", action="store_true")
    args = ap.parse_args()

    docs = json.loads(MANIFEST.read_text(encoding="utf-8"))
    paths = [d["path"] for d in docs]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    counts: dict[str, int] = {}
    total_chars = 0
    empty_files: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(extract_one, p, args.out_dir, args.force, not args.no_ocr) for p in paths]
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            rel, method, nchars = fut.result()
            counts[method] = counts.get(method, 0) + 1
            total_chars += nchars
            if nchars == 0:
                empty_files.append(rel)
            if i % 500 == 0 or i == len(paths):
                elapsed = time.time() - t0
                print(
                    f"[{i}/{len(paths)}] {elapsed:.1f}s | methods={counts} | empty={len(empty_files)}",
                    flush=True,
                )

    stats = {
        "total_manifest_files": len(paths),
        "methods": counts,
        "total_chars": total_chars,
        "empty_count": len(empty_files),
        "elapsed_s": round(time.time() - t0, 1),
    }
    (args.out_dir / "_extraction_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print("DONE:", json.dumps(stats), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
