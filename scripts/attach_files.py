#!/usr/bin/env python3
"""Attach the files an answer delivers to its run record, as text, so a grader reads what the user would open.

For every answer that links a produced file (`[label](artifact:out/name.ext)`), download the file from the agent
run and store its text under `files: [{name, chars, text}]`. Spreadsheets become CSV text, PDFs plain text; images
are skipped. Usage: attach_files.py <run.json>... (uses the `vertesia` CLI on PATH; idempotent).
"""
import json, re, subprocess, sys, tempfile, os, zipfile, concurrent.futures as cf
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

LINK = re.compile(r"\]\(<?artifact:([^)>]+?)>?\)")
TEXT_EXT = {"csv", "md", "txt", "json", "tsv", "html"}
MAX_CHARS = 40000
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def xlsx_text(path):
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
    # Date cells are stored as serial numbers; print them as dates, as the spreadsheet shows them.
    date_styles = set()
    if "xl/styles.xml" in z.namelist():
        st = ET.fromstring(z.read("xl/styles.xml"))
        custom = {int(n.get("numFmtId")): n.get("formatCode", "") for n in st.iter("{%s}numFmt" % NS["m"])}
        xfs = st.find("m:cellXfs", NS)
        for i, xf in enumerate(xfs.findall("m:xf", NS) if xfs is not None else []):
            fid = int(xf.get("numFmtId", 0))
            code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", custom.get(fid, ""))
            if 14 <= fid <= 22 or 45 <= fid <= 47 or re.search(r"[ydm]", code, re.I):
                date_styles.add(i)
    out = []
    for name in sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
        out.append(f"# {os.path.basename(name)}")
        for row in ET.fromstring(z.read(name)).iter("{%s}row" % NS["m"]):
            cells = []
            for c in row.findall("m:c", NS):
                v = c.find("m:v", NS)
                if c.get("t") == "s" and v is not None:
                    val = shared[int(v.text)]
                elif c.get("t") == "inlineStr":
                    val = "".join(t.text or "" for t in c.iter("{%s}t" % NS["m"]))
                else:
                    val = v.text if v is not None else ""
                    if val and int(c.get("s", -1)) in date_styles:
                        try:
                            val = (datetime(1899, 12, 30) + timedelta(days=float(val))).strftime("%Y-%m-%d")
                        except ValueError:
                            pass
                cells.append((val or "").replace("\n", " "))
            out.append(" | ".join(cells))
    return "\n".join(out)


def to_text(path, ext):
    if ext in TEXT_EXT:
        return open(path, errors="replace").read()
    if ext == "xlsx":
        return xlsx_text(path)
    if ext == "pdf":
        return subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=60).stdout
    return None


def fetch(e, profile=None, env=None):
    names = list(dict.fromkeys(LINK.findall(e.get("answer") or "")))
    files = []
    for name in names:
        name = name.strip()
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in TEXT_EXT | {"xlsx", "pdf"}:
            continue
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f." + ext)
            cmd = ["vertesia"] + (["-p", profile] if profile else []) + ["agents", "artifacts", "download", name, "--run-id", e["run_id"], "-o", p]
            for _ in range(3):
                subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
                if os.path.exists(p) and os.path.getsize(p) > 0:
                    break
            if not os.path.exists(p) or os.path.getsize(p) == 0:
                files.append({"name": name, "error": "not downloadable"})
                continue
            try:
                t = to_text(p, ext)
            except Exception as ex:
                files.append({"name": name, "error": f"unreadable: {type(ex).__name__}"})
                continue
            if t is not None:
                files.append({"name": name, "chars": len(t), "text": t[:MAX_CHARS]})
    return files


def main():
    args = sys.argv[1:]
    profile = None
    token_profile = None
    paths = []
    i = 0
    while i < len(args):
        if args[i] in ("-p", "--profile") and i + 1 < len(args):
            profile = args[i + 1]
            i += 2
        elif args[i] == "--token-profile" and i + 1 < len(args):
            token_profile = args[i + 1]
            i += 2
        else:
            paths.append(args[i])
            i += 1
    env = None
    if token_profile:
        tok = subprocess.check_output(["vertesia", "-p", token_profile, "auth", "token"], text=True, stderr=subprocess.DEVNULL, timeout=20).strip()
        env = dict(os.environ, VERTESIA_TOKEN=tok)
    for path in paths:
        d = json.load(open(path))
        todo = [
            e for e in d["answers"]
            if e.get("run_id") and LINK.search(e.get("answer") or "")
            and ("files" not in e or any(f.get("error") == "not downloadable" for f in (e.get("files") or [])))
        ]
        with cf.ThreadPoolExecutor(6) as ex:
            for e, files in zip(todo, ex.map(lambda item: fetch(item, profile=profile, env=env), todo)):
                if files:
                    e["files"] = files
        json.dump(d, open(path, "w"), indent=1, ensure_ascii=False)
        ok = sum(1 for e in todo for f in e.get("files", []) if "text" in f)
        bad = [(e["id"], f["name"]) for e in todo for f in e.get("files", []) if "error" in f]
        print(os.path.basename(path), "answers with links", len(todo), "files attached", ok, "failed", bad)


if __name__ == "__main__":
    main()
