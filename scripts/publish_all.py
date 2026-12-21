#!/usr/bin/env python3
"""One-command automated publisher for Paper Trail v2.1.

Runs the complete, repeatable release pipeline:
  1. Validates docs/data/questions.json against paper-trail-private rubrics (prompt/kind/split/hardcore
     sync across all 150 questions) and verifies every open-question source_files path exists in library/.
  2. Runs scripts/publish_v2_leaderboard.py using scripts/publish_manifest.json (base cohort + per-model
     overrides), writing docs/data/{leaderboard,tokens,questions}.json and README / HF README tables.
  3. Rebuilds data/leaderboard.parquet and data/questions.parquet via scripts/publish_hf_dataset.py
     (auto-falls back to `uv run --with pyarrow` when pyarrow is not installed in the active Python).
  4. Refreshes and verifies data/v2.1-checksums.sha256.
  5. Runs the full unit test suite (scripts/test_*.py).
  6. With --commit or --push, commits ONLY the allowlisted public release outputs (never runs/ or
     private files) and optionally pushes to origin/main (which triggers GitHub Pages + HF sync).

Usage:
  python3 scripts/publish_all.py
  python3 scripts/publish_all.py --as-of 2026-12-22 --commit -m "Refresh leaderboard"
  python3 scripts/publish_all.py --push -m "Publish new model run"
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "scripts" / "publish_manifest.json"
DEFAULT_PRIVATE = ROOT.parent / "paper-trail-private"

CHECKSUM_FILES = [
    "docs/data/questions.json",
    "data/questions.parquet",
    "data/documents.parquet",
    "docs/data/leaderboard.json",
    "data/leaderboard.parquet",
    "docs/data/tokens.json",
    "data/previously-published.json",
    "submission-template.json",
    "GRADING.md",
]

PUBLISH_OUTPUTS = [
    "README.md",
    "huggingface/README.md",
    "docs/index.html",
    "docs/data/leaderboard.json",
    "docs/data/questions.json",
    "docs/data/tokens.json",
    "data/leaderboard.parquet",
    "data/questions.parquet",
    "data/v2.1-checksums.sha256",
    "scripts/publish_manifest.json",
    "scripts/publish_v2_leaderboard.py",
    "scripts/publish_all.py",
    "scripts/test_question_release.py",
]


def run(cmd: list[str], cwd: Path = ROOT) -> None:
    print(f"+ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def validate_questions_sync(private: Path) -> None:
    qs_path = ROOT / "docs" / "data" / "questions.json"
    qs = json.loads(qs_path.read_text(encoding="utf-8"))
    lib = ROOT / "library"

    # 1. Open questions must have answers and valid library paths (when library/ is present).
    for q in qs:
        if q.get("split") == "open":
            if not (q.get("answer") or "").strip():
                sys.exit(f"ERROR: open question {q['id']} has empty answer in {qs_path}")
            if lib.is_dir():
                for sf in q.get("source_files") or []:
                    if not (lib / sf).exists():
                        sys.exit(f"ERROR: open question {q['id']} references missing file library/{sf}")

    # 2. Metadata sync against private rubrics (id, question, kind, split, hardcore).
    rubrics_path = private / "gold-keys" / "paper-trail-v2.1-rubrics-PRIVATE.json"
    if not rubrics_path.exists():
        print(f"NOTE: {rubrics_path} not present; skipping rubric metadata sync check")
        return
    raw = json.loads(rubrics_path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else (raw.get("rubrics") or raw.get("questions") or list(raw.values()))
    rubs = {r["id"]: r for r in items if isinstance(r, dict) and "id" in r}
    diffs = []
    for q in qs:
        r = rubs.get(q["id"])
        if not r:
            diffs.append(f"{q['id']}: missing from rubrics")
            continue
        for field in ("question", "kind", "split", "hardcore"):
            if q.get(field) != r.get(field):
                diffs.append(f"{q['id']}.{field}: public={q.get(field)!r} != rubric={r.get(field)!r}")
    if diffs:
        sys.exit("ERROR: docs/data/questions.json out of sync with private rubrics:\n  " + "\n  ".join(diffs))
    print(f"OK: validated {len(qs)} questions (0 metadata diffs, all open source_files verified)")


def sync_system_counts() -> None:
    """Keep static configuration counts in docs/index.html, README.md, and huggingface/README.md in sync."""
    lb = json.loads((ROOT / "docs" / "data" / "leaderboard.json").read_text(encoding="utf-8"))
    n = int(lb["n_systems"])

    idx = ROOT / "docs" / "index.html"
    txt = idx.read_text(encoding="utf-8")
    txt = re.sub(r'(<b id="nsys-fact">)\d+(</b>)', rf'\g<1>{n}\2', txt)
    txt = re.sub(r'(<span id="nsys">)\d+(</span>)', rf'\g<1>{n}\2', txt)
    txt = re.sub(r'(<span class="nsys">)\d+(</span>)', rf'\g<1>{n}\2', txt)
    idx.write_text(txt, encoding="utf-8")

    readme = ROOT / "README.md"
    rtxt = readme.read_text(encoding="utf-8")
    rtxt = re.sub(r'\b\d+-configuration v2\.1 Strict', f'{n}-configuration v2.1 Strict', rtxt)
    rtxt = re.sub(r'\(\d+ systems, Strict −1 primary\)', f'({n} systems, Strict −1 primary)', rtxt)
    readme.write_text(rtxt, encoding="utf-8")

    hf = ROOT / "huggingface" / "README.md"
    htxt = hf.read_text(encoding="utf-8")
    htxt = re.sub(r'report all \d+ systems graded', f'report all {n} systems graded', htxt)
    htxt = re.sub(r'(\| `leaderboard` \| `v2_1` \| )\d+( \|)', rf'\g<1>{n}\2', htxt)
    htxt = re.sub(r'how many of the \d+ published v2\.1 configurations', f'how many of the {n} published v2.1 configurations', htxt)
    htxt = re.sub(r'and `solved_of` \(\d+ for open;', f'and `solved_of` ({n} for open;', htxt)
    hf.write_text(htxt, encoding="utf-8")
    print(f"OK: synced static system count ({n}) across docs/index.html, README.md, huggingface/README.md")


def rebuild_parquets() -> None:
    try:
        import pyarrow  # noqa: F401
        cmd = [sys.executable, "scripts/publish_hf_dataset.py"]
    except ImportError:
        uv = shutil.which("uv")
        if not uv:
            sys.exit("ERROR: pyarrow not installed and `uv` not found in PATH")
        cmd = [uv, "run", "--with", "pyarrow", "python3", "scripts/publish_hf_dataset.py"]
    run(cmd)


def refresh_and_verify_checksums() -> None:
    lines = []
    for rel in CHECKSUM_FILES:
        fp = ROOT / rel
        if not fp.exists():
            sys.exit(f"ERROR: expected checksum target missing: {rel}")
        h = hashlib.sha256(fp.read_bytes()).hexdigest()
        lines.append(f"{h}  {rel}\n")
    out = ROOT / "data" / "v2.1-checksums.sha256"
    out.write_text("".join(lines), encoding="utf-8")
    run(["shasum", "-a", "256", "-c", "data/v2.1-checksums.sha256"])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--private-repo", type=Path, default=DEFAULT_PRIVATE)
    ap.add_argument("--as-of", default=dt.date.today().isoformat())
    ap.add_argument("--commit", action="store_true", help="stage allowlisted publish files and commit")
    ap.add_argument("--push", action="store_true", help="commit and push to origin/main")
    ap.add_argument("-m", "--message", default=None, help="git commit message (used with --commit/--push)")
    args = ap.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    validate_questions_sync(args.private_repo)

    cmd = [
        sys.executable, "scripts/publish_v2_leaderboard.py",
        "--studio-suffix", manifest["studio_suffix"],
        "--private-repo", str(args.private_repo),
        "--as-of", args.as_of,
    ]
    if manifest.get("studio_runs_dir"):
        cmd += ["--studio-runs-dir", str((ROOT / manifest["studio_runs_dir"]).resolve())]
    if manifest.get("studio_grades_dir"):
        cmd += ["--studio-grades-dir", str((ROOT / manifest["studio_grades_dir"]).resolve())]
    if manifest.get("studio_override_runs_dir"):
        cmd += ["--studio-override-runs-dir", str((ROOT / manifest["studio_override_runs_dir"]).resolve())]
    if manifest.get("studio_override_grades_dir"):
        cmd += ["--studio-override-grades-dir", str((ROOT / manifest["studio_override_grades_dir"]).resolve())]
    for slug, run_id in (manifest.get("studio_overrides") or {}).items():
        cmd += ["--studio-override", f"{slug}={run_id}"]
    run(cmd)

    sync_system_counts()
    rebuild_parquets()
    refresh_and_verify_checksums()
    run([sys.executable, "-m", "unittest", "discover", "-s", "scripts", "-p", "test_*.py", "-v"])

    if args.commit or args.push:
        to_stage = [f for f in PUBLISH_OUTPUTS if (ROOT / f).exists()]
        run(["git", "add", "--", *to_stage])
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if diff.returncode == 0:
            print("Nothing changed to commit.")
            return 0
        msg = args.message or f"Publish Paper Trail leaderboard update ({args.as_of})"
        run(["git", "commit", "-m", msg])
        if args.push:
            run(["git", "push", "origin", "main"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
