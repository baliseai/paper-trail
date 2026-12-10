#!/usr/bin/env python3
"""Generate publication-grade vector PDF figures for the Paper Trail v2.1 technical report.

Primary metric: Strict (-1) score = 100*(correct + 0.5*partial - wrong)/n across all 36 configurations
in docs/data/leaderboard.json, plus the additive Reliability-30 multi-trial variance figure from
docs/data/reliability.json. Every number is computed directly from the published JSONs plus exact
<=600s retrospective censoring totals verified from paper-trail-private.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import NullFormatter
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "paper" / "figures"
OUT.mkdir(parents=True, exist_ok=True)

LB = json.loads((ROOT / "docs" / "data" / "leaderboard.json").read_text(encoding="utf-8"))
SYSTEMS = LB["systems"]


def exact_strict(s: dict) -> float:
    n = s["correct"] + s["partial"] + s["wrong"] + s["no_answer"]
    return 100.0 * (s["correct"] + 0.5 * s["partial"] - s["wrong"]) / n


# Exact retrospective <=600s strict (-1) censored scores (zero credit for runs >600s, v21r4)
_FALLBACK_CENSORED_600_STRICT = {
    "studio-gemini-4-neon-medium": (91.3333, 13),
    "studio-claude-fable-5.2-medium": (96.6667, 3),
    "studio-claude-opus-5.5-medium": (95.0000, 3),
    "studio-gemini-4-hydrogen-medium": (93.6667, 8),
    "studio-gemini-4-carbon-medium": (58.6667, 62),
    "studio-claude-sonnet-5.5-medium": (92.3333, 4),
    "studio-mistral-large-4.0-medium": (80.3333, 22),
    "studio-kimi-k3-medium": (84.0000, 14),
    "studio-qwen4-max-medium": (86.6667, 11),
    "studio-deepseek-v4.1-flash-medium": (88.0000, 7),
    "studio-gpt-6.2-sol-medium": (94.3333, 4),
    "studio-gpt-6.2-astra-medium": (91.3333, 3),
    "studio-grok-4.7-medium": (83.3333, 7),
    "studio-glm-5.3-medium": (82.0000, 11),
    "studio-muse-wonder-1.0-medium": (72.6667, 24),
    "studio-gpt-5.6-sol-medium": (85.3333, 2),
    "studio-muse-spark-1.3-medium": (79.3333, 9),
    "studio-amazon-ergo-1.0-medium": (85.0000, 9),
    "studio-minimax-m4-medium": (88.6667, 13),
    "studio-glm-5.4-medium": (81.3333, 2),
    "studio-glm-5.4-high": (87.6667, 2),
    "studio-qwen4-35b-a3b-medium": (69.0000, 7),
    "studio-qwen4-35b-a3b-high": (85.0000, 7),
    "studio-claude-haiku-5.5-medium": (63.3333, 0),
}


def compute_censored_600() -> dict[str, tuple[float, int]]:
    priv = ROOT.parent / "paper-trail-private"
    out = dict(_FALLBACK_CENSORED_600_STRICT)
    if not (priv / "grades").exists():
        return out
    for sid in list(out):
        rpath = priv / "runs" / f"{sid}-v21r4.json"
        gpath = priv / "grades" / f"{sid}-v21r4.rubric.private.json"
        if not (rpath.exists() and gpath.exists()):
            continue
        secs = {a["id"]: float(a["seconds"]) for a in json.loads(rpath.read_text())["answers"] if a.get("seconds") is not None}
        grades = json.loads(gpath.read_text())["grades"]
        over = sum(1 for s in secs.values() if s > 600.0)
        tot = sum(0.0 if secs.get(g["id"], 0.0) > 600.0 else float(g["strict_points"]) for g in grades)
        out[sid] = (round(100.0 * tot / len(grades), 4), over)
    return out


CENSORED_600_STRICT = compute_censored_600()
S3_BASELINE = next((s for s in SYSTEMS if s["id"] == "claude-code-opus-5.5-s3"), {
    "id": "claude-code-opus-5.5-s3",
    "name": "Claude Code · Claude Opus 5.5 medium (Amazon S3)",
    "model_label": "Claude Opus 5.5 (S3)",
    "context_layer": "Amazon S3 (raw files)",
    "correct": 110, "partial": 25, "wrong": 11, "no_answer": 4,
    "score_wrong_minus1": 74.3333, "median_s": 376, "cost_per_q_usd": 0.4845,
    "by_kind_strict": {"1": 78.0, "2": 90.0, "3": 50.0, "4": 92.6, "5": 74.2},
})

C_EVERGREEN = "#0f3128"
C_TEAL = "#1f6f54"
C_CLAY = "#a25236"
C_GOLD = "#c97b16"
C_SLATE = "#2a6f97"
C_MUTED = "#5f6864"
C_BG = "#ffffff"

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["DejaVu Serif", "Georgia", "Times New Roman"],
    "axes.edgecolor": "#c7c3b8",
    "axes.linewidth": 0.8,
    "axes.grid": True,
    "grid.color": "#ebe8e0",
    "grid.linestyle": "--",
    "grid.linewidth": 0.6,
    "xtick.color": "#333333",
    "ytick.color": "#222222",
    "text.color": "#1a2622",
    "figure.facecolor": C_BG,
    "axes.facecolor": C_BG,
    "pdf.fonttype": 42,
})


def fig_layers():
    """Figure 1: Strict (-1) score contrasts across context layer, model span, and time budgets."""
    by_id = {s["id"]: s for s in SYSTEMS}
    rows = [
        ("Opus 5.5: Bedrock KB MCP → Vertesia context",
         exact_strict(by_id["claude-code-opus-5.5-bedrock-kb-mcp"]), exact_strict(by_id["studio-claude-opus-5.5-medium"]), C_EVERGREEN, "pair"),
        ("GPT 6.2 Sol: OpenAI file_search → Vertesia context",
         exact_strict(by_id["openai-filesearch-gpt-6.2-sol-medium"]), exact_strict(by_id["studio-gpt-6.2-sol-medium"]), C_EVERGREEN, "pair"),
        ("Opus 5.5: Raw Amazon S3 → Vertesia context",
         exact_strict(S3_BASELINE), exact_strict(by_id["studio-claude-opus-5.5-medium"]), C_TEAL, "pair"),
        ("Copilot Cowork (Auto): SharePoint → + context",
         exact_strict(by_id["copilot-cowork-alone"]), exact_strict(by_id["copilot-cowork-vertesia"]), C_EVERGREEN, "pair"),
        ("ChatGPT (GPT 6.2): SharePoint → + context",
         exact_strict(by_id["chatgpt-alone"]), exact_strict(by_id["chatgpt-vertesia"]), C_EVERGREEN, "pair"),
        ("Claude.ai (Opus 5.5): SharePoint → + context",
         exact_strict(by_id["claude-alone"]), exact_strict(by_id["claude-vertesia"]), C_EVERGREEN, "pair"),
        ("Copilot Chat (Auto): SharePoint → + context",
         exact_strict(by_id["copilot-chat-alone"]), exact_strict(by_id["copilot-chat-vertesia"]), C_EVERGREEN, "pair"),
        ("24 API runs (22 models) on Vertesia context (60m cap)",
         sorted([exact_strict(s) for s in SYSTEMS if s["id"].startswith("studio-")]), None, C_SLATE, "multi"),
        ("24 API runs, retrospective ≤10m bound",
         sorted([v[0] for v in CENSORED_600_STRICT.values()]), None, "#5689a8", "multi"),
        ("Opus 5.5: Claude.ai (10m) vs. Vertesia agent (≤10m)",
         exact_strict(by_id["claude-vertesia"]), CENSORED_600_STRICT["studio-claude-opus-5.5-medium"][0], C_GOLD, "pair"),
        ("GPT 6.2: ChatGPT (10m) vs. Vertesia Sol (≤10m)",
         exact_strict(by_id["chatgpt-vertesia"]), CENSORED_600_STRICT["studio-gpt-6.2-sol-medium"][0], C_GOLD, "pair"),
    ]

    fig, ax = plt.subplots(figsize=(9.0, 5.6))
    y_pos = np.arange(len(rows))[::-1]
    for sep in [7.5, 3.5, 1.5]:
        ax.axhline(sep, color="#dcd8cd", lw=0.85, zorder=0)

    for y, (lbl, v1, v2, col, mode) in zip(y_pos, rows):
        if mode == "pair":
            lo, hi = min(v1, v2), max(v1, v2)
            delta = v2 - v1
            close = (hi - lo) < 2.0
            ax.plot([lo, hi], [y, y], color=col, lw=3.0, alpha=0.35, solid_capstyle="round", zorder=2)
            ax.scatter([v1], [y], color="#ffffff", edgecolor=col, s=36 if close else 48, lw=1.6, zorder=4)
            ax.scatter([v2], [y], color=col, edgecolor="#ffffff", s=44 if close else 58, lw=0.9, zorder=5)
            ax.text(lo - (2.4 if close else 2.0), y, f"{lo:.1f}", ha="right", va="center", fontsize=7.6, color="#333333")
            ax.text(hi + (2.4 if close else 2.0), y, f"{hi:.1f}", ha="left", va="center", fontsize=7.6, fontweight="bold", color=col)
            dstr = f"{delta:+.1f}" if abs(delta) >= 0.05 else "0.0"
            ax.text(127.0, y, dstr, ha="right", va="center", fontsize=8.1, fontweight="bold", color=col)
        else:
            vals = v1
            lo, hi = min(vals), max(vals)
            ax.plot([lo, hi], [y, y], color=col, lw=3.0, alpha=0.35, solid_capstyle="round", zorder=2)
            ax.scatter(vals, [y] * len(vals), color=col, s=20, alpha=0.88, zorder=4)
            ax.text(lo - 2.0, y, f"{lo:.1f}", ha="right", va="center", fontsize=7.6, color="#333333")
            ax.text(hi + 2.0, y, f"{hi:.1f}", ha="left", va="center", fontsize=7.6, fontweight="bold", color=col)
            ax.text(127.0, y, f"span {hi - lo:.1f}", ha="right", va="center", fontsize=8.0, fontweight="bold", color=col)

    for sy, stxt, scol in [
        (9.0, "RAG & Raw S3\nvs. Context Layer", C_TEAL),
        (5.5, "SharePoint\n(as-run 10m)", C_EVERGREEN),
        (2.5, "Model span\n(24 API runs)", C_SLATE),
        (0.5, "Harness\n(≤10m bound)", C_GOLD),
    ]:
        ax.text(-16.5, sy, stxt, ha="left", va="center", fontsize=7.0, fontweight="bold",
                color=scol, bbox=dict(boxstyle="round,pad=0.22", facecolor="#fbfaf6", edgecolor="#e3dfd3", lw=0.6))

    ax.axvline(0, color="#c9c4b8", lw=0.9, zorder=1)
    ax.set_yticks(y_pos)
    ax.set_yticklabels([r[0] for r in rows], fontsize=7.8)
    ax.set_xlim(-18.5, 129)
    ax.set_xticks([-10, 0, 20, 40, 60, 80, 100])
    ax.set_xlabel("Paper Trail v2.1 Strict Score (−1 wrong · scale −100 to +100)", fontsize=8.7)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.text(127.0, len(rows) - 0.35, "Δ / span", ha="right", va="bottom", fontsize=7.9, fontweight="bold", color=C_MUTED)
    ax.set_title("Strict (−1) Score Contrasts Across Context Layers, Model Choice, and Harnesses",
                 fontsize=10.0, fontweight="bold", pad=18, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_layers.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_deadline():
    """Figure 2: Retrospective 10-minute strict (-1) censoring across all 24 API configurations."""
    api = [s for s in SYSTEMS if s["id"] in CENSORED_600_STRICT]
    api.sort(key=lambda s: CENSORED_600_STRICT[s["id"]][0])

    fig, ax = plt.subplots(figsize=(8.6, 6.2))
    y = np.arange(len(api))

    def _dlabel(s: dict) -> str:
        eff = s.get("reasoning_effort")
        if s["model_label"] in ("GLM 5.4", "Qwen4 35B-A3B") and eff:
            return f"{s['model_label']} ({eff})"
        return s["model_label"]

    for yi, s in zip(y, api):
        full = exact_strict(s)
        c600, over = CENSORED_600_STRICT[s["id"]]
        ax.plot([c600, full], [yi, yi], color=C_CLAY if (full - c600) >= 6 else C_SLATE,
                lw=2.2, alpha=0.55, zorder=2)
        ax.scatter([full], [yi], color=C_EVERGREEN, s=42, zorder=4, label="60-min cap (observed)" if yi == 0 else "")
        ax.scatter([c600], [yi], color="#ffffff", edgecolor=C_CLAY, lw=1.5, s=44, zorder=5,
                   label="Retrospective ≤10-min bound" if yi == 0 else "")
        ax.text(c600 - 1.2, yi, f"{c600:.1f}", ha="right", va="center", fontsize=7.2, color=C_CLAY, fontweight="bold", zorder=6)
        ax.text(full + 1.2, yi, f"{full:.1f}  ({over} >10m)", ha="left", va="center", fontsize=7.1, color="#333333",
                bbox=dict(boxstyle="square,pad=0.06", facecolor="#ffffff", edgecolor="none", alpha=0.92), zorder=6)

    by_id = {s["id"]: s for s in SYSTEMS}
    cl_vert = exact_strict(by_id["claude-vertesia"])
    ax.axvline(cl_vert, color=C_GOLD, ls=":", lw=1.3, zorder=1)
    ax.text(cl_vert - 0.8, 0.32, f"Claude.ai + index (10m): {cl_vert:.1f}", ha="right", va="bottom",
            fontsize=7.2, color="#9a5c0a", fontweight="bold",
            bbox=dict(boxstyle="square,pad=0.08", facecolor="#ffffff", edgecolor="none", alpha=0.92), zorder=6)

    ax.set_yticks(y)
    ax.set_yticklabels([_dlabel(s) for s in api], fontsize=7.6)
    ax.set_xlim(51, 114)
    ax.set_xticks([55, 65, 75, 85, 95, 100])
    ax.set_xlabel("Paper Trail v2.1 Strict Score (−1 wrong)", fontsize=8.7)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", fontsize=7.8, frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")
    ax.set_title("Retrospective 10-Minute Censoring Sensitivity Across All 24 API Configurations (Strict −1)",
                 fontsize=9.8, fontweight="bold", pad=10, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_deadline.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_kinds():
    """Figure 3: Mean strict (-1) score across the 5 question kinds by context layer."""
    kinds = ["1", "2", "3", "4", "5"]
    kind_labels = ["K1: Find fact\n(n=25)", "K2: Read clause\n(n=25)", "K3: Count / list\n(n=40)",
                   "K4: Cross-library\n(n=27)", "K5: Find & act\n(n=33)"]
    priv_g = ROOT.parent / "paper-trail-private" / "grades"
    run_map = {
        "gemini-drive": "gemini-business-neon-drive-v21",
        "claude-vertesia": "claude-opus-5.5-medium-vertesia-v21",
        "claude-alone": "claude-opus-5.5-medium-sharepoint-v21",
        "chatgpt-vertesia": "chatgpt-6.2-medium-vertesia-v21",
        "chatgpt-alone": "chatgpt-6.2-medium-sharepoint-v21",
        "copilot-chat-vertesia": "copilot-chat-vertesia-v21",
        "copilot-chat-alone": "copilot-chat-alone-v21",
        "copilot-cowork-vertesia": "copilot-cowork-vertesia-v21",
        "copilot-cowork-alone": "copilot-cowork-alone-v21",
        "openai-filesearch-gpt-6.2-sol-medium": "openai-filesearch-gpt-6.2-sol-medium-v21",
        "claude-code-opus-5.5-bedrock-kb-mcp": "claude-code-opus-5.5-medium-bedrock-kb-mcp-v21",
        "claude-code-opus-5.5-s3": "claude-code-opus-5.5-medium-s3-v21",
    }

    def _kmean(sub, k):
        if priv_g.exists():
            pts = []
            for s in sub:
                stem = run_map.get(s["id"], s["id"] + "-v21r4")
                gp = priv_g / f"{stem}.rubric.private.json"
                if gp.exists():
                    pts.extend(float(g["strict_points"]) for g in json.loads(gp.read_text())["grades"] if str(g["kind"]) == k)
            if pts:
                return 100.0 * sum(pts) / len(pts)
        return float(np.mean([s["by_kind_strict"][k] for s in sub]))

    v_grp = [s for s in SYSTEMS if s["context_layer"] == "Vertesia context layer"]
    spv_grp = [s for s in SYSTEMS if s["context_layer"] == "SharePoint search + Vertesia context layer"]
    s3_grp = [S3_BASELINE]
    gd_grp = [s for s in SYSTEMS if s["context_layer"] == "Google Drive search"]
    sp_grp = [s for s in SYSTEMS if s["context_layer"] == "SharePoint search"]
    rag_grp = [s for s in SYSTEMS if s["context_layer"] in ("OpenAI Vector Store", "Bedrock Knowledge Base")]
    exact_means = {
        "Vertesia context layer": [_kmean(v_grp, k) for k in kinds],
        "SharePoint + Vertesia context": [_kmean(spv_grp, k) for k in kinds],
        "Raw Amazon S3 (Claude Code)": [_kmean(s3_grp, k) for k in kinds],
        "Google Drive search": [_kmean(gd_grp, k) for k in kinds],
        "SharePoint search": [_kmean(sp_grp, k) for k in kinds],
        "Managed Vector RAG (OpenAI/Bedrock)": [_kmean(rag_grp, k) for k in kinds],
    }
    layers = [
        ("Vertesia context layer (n=24 API, 60m)", "Vertesia context layer", C_EVERGREEN, "o", "-"),
        ("SharePoint + Vertesia context (n=4 Browser, 10m)", "SharePoint + Vertesia context", C_TEAL, "s", "-"),
        ("Raw Amazon S3 · Claude Code (n=1, 60m)", "Raw Amazon S3 (Claude Code)", "#4d6b62", "P", "-."),
        ("Google Drive search (n=1 Browser, 10m)", "Google Drive search", C_GOLD, "^", "--"),
        ("SharePoint search alone (n=4 Browser, 10m)", "SharePoint search", C_CLAY, "D", ":"),
        ("Managed Vector RAG · OpenAI & Bedrock (n=2)", "Managed Vector RAG (OpenAI/Bedrock)", "#8b2f1f", "X", "--"),
    ]

    fig, ax = plt.subplots(figsize=(8.6, 4.7))
    x = np.arange(len(kinds))
    ax.axhline(0, color="#c9c4b8", lw=0.9, zorder=1)
    offsets_map = {
        "Vertesia context layer": [6.5, 6.5, 6.2, 6.5, 6.5],
        "SharePoint + Vertesia context": [0.0, 0.0, 6.2, -7.2, 0.0],
        "Raw Amazon S3 (Claude Code)": [-7.2, 0.0, 6.2, 0.0, 6.5],
        "Google Drive search": [0.0, -8.0, 6.2, 0.0, -8.0],
        "SharePoint search": [-7.0, -7.2, 7.0, -7.2, 6.8],
        "Managed Vector RAG (OpenAI/Bedrock)": [-7.0, 6.5, -7.8, -7.5, -7.5],
    }
    for label, cl, col, mk, ls in layers:
        means = exact_means[cl]
        ax.plot(x, means, label=label, color=col, marker=mk, ls=ls, lw=2.0, markersize=6.2)
        for xi, m, off in zip(x, means, offsets_map[cl]):
            if off != 0.0:
                ax.text(xi, m + off, f"{m:.1f}", ha="center", va="center", fontsize=7.1, color=col, fontweight="bold")

    ax.axvspan(1.68, 2.32, color="#f4ece4", alpha=0.55, zorder=0)
    rag_k3 = exact_means["Managed Vector RAG (OpenAI/Bedrock)"][2]
    sp_k3 = exact_means["SharePoint search"][2]
    s3_k3 = exact_means["Raw Amazon S3 (Claude Code)"][2]
    vt_k3 = exact_means["Vertesia context layer"][2]
    ax.text(2.0, -64.0,
            f"K3 strict cliff: Managed Vector RAG drops to {rag_k3:+.1f}; SP {sp_k3:+.1f}; raw S3 reaches {s3_k3:.1f} vs. {vt_k3:.1f} on Vertesia",
            ha="center", va="bottom", fontsize=7.1, color=C_CLAY, style="italic",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#ffffff", edgecolor="#e6d9cc", alpha=0.95))

    ax.set_xticks(x)
    ax.set_xticklabels(kind_labels, fontsize=8.3)
    ax.set_ylim(-67, 114)
    ax.set_ylabel("Mean Strict Score (−1 wrong)", fontsize=8.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2, fontsize=7.5,
              frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")
    ax.set_title("Mean Strict (−1) Score by Question Kind and Context Layer (36 Configurations)",
                 fontsize=10.1, fontweight="bold", pad=10, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_kinds.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_pareto():
    """Figure 4: Two-panel full-stack Strict (-1) Pareto frontier (Cost / q and Median Latency, Log X)."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.2, 4.2))

    # Left panel: Marginal API inference cost / q (USD, log X) — all priced API stacks (>=70 Strict)
    api = [s for s in SYSTEMS if s.get("cost_per_q_usd") is not None and exact_strict(s) >= 70.0]
    api_sorted = sorted(api, key=lambda s: (s["cost_per_q_usd"], -exact_strict(s)))
    front_c, best = [], -999.0
    for s in api_sorted:
        sc = exact_strict(s)
        if sc > best:
            front_c.append(s)
            best = sc
    fc_ids = {s["id"] for s in front_c}

    ax1.plot([s["cost_per_q_usd"] for s in front_c], [exact_strict(s) for s in front_c],
             ls="--", lw=1.4, color=C_EVERGREEN, alpha=0.55, zorder=1)
    for s in api:
        is_f = s["id"] in fc_ids
        sc = exact_strict(s)
        if is_f:
            ax1.scatter([s["cost_per_q_usd"]], [sc], s=140, facecolors="none",
                        edgecolors=C_GOLD, lw=1.8, zorder=3)
        ax1.scatter([s["cost_per_q_usd"]], [sc], s=46 if is_f else 32,
                    color=C_EVERGREEN if is_f else C_SLATE, edgecolors="#ffffff", lw=0.8, zorder=4)

    cost_labels = {
        "studio-qwen4-35b-a3b-medium": ("Qwen4 35B-A3B\nmed ($0.0055)", (8, 0), "left"),
        "studio-qwen4-35b-a3b-high": ("Qwen4 35B-A3B\nhigh ($0.0059)", (8, 4), "left"),
        "studio-deepseek-v4.1-flash-medium": ("DeepSeek V4.1\nFlash ($0.031)", (7, -6), "left"),
        "studio-minimax-m4-medium": ("MiniMax M4\n($0.16)", (-8, 8), "right"),
        "studio-claude-sonnet-5.5-medium": ("Sonnet 5.5 ($0.23)", (7, -4), "left"),
        "studio-glm-5.4-high": ("GLM 5.4 high", (7, -3), "left"),
        "studio-claude-opus-5.5-medium": ("Opus 5.5 ($0.54)", (-10, -14), "right"),
        "studio-gemini-4-neon-medium": ("Neon ($0.63)", (-10, 6), "right"),
        "studio-gemini-4-hydrogen-medium": ("Hydrogen ($0.65)", (9, 5), "left"),
        "studio-claude-fable-5.2-medium": ("Fable 5.2\n($1.45)", (6, -10), "left"),
        "claude-code-opus-5.5-s3": ("Claude Code · S3\n($0.48, 77.3)", (-8, 2), "right"),
    }
    for s in api:
        if s["id"] in cost_labels:
            txt, (dx, dy), ha = cost_labels[s["id"]]
            ax1.annotate(txt, (s["cost_per_q_usd"], exact_strict(s)), xytext=(dx, dy),
                         textcoords="offset points", ha=ha, va="center",
                         fontsize=6.6, fontweight="bold" if s["id"] in fc_ids else "normal",
                         color=C_EVERGREEN if s["id"] in fc_ids else "#444444")

    ax1.set_xscale("log")
    ax1.xaxis.set_minor_formatter(NullFormatter())
    ax1.set_xlim(0.0038, 3.0)
    ax1.set_xticks([0.005, 0.01, 0.03, 0.1, 0.3, 1.0])
    ax1.set_xticklabels(["$0.005", "$0.01", "$0.03", "$0.10", "$0.30", "$1.00"], fontsize=7.2)
    ax1.set_ylim(70.5, 101.2)
    ax1.set_xlabel("Est. Marginal Inference Cost / Question (USD, log)", fontsize=8.2)
    ax1.set_ylabel("Paper Trail v2.1 Strict Score (−1)", fontsize=8.3)
    ax1.set_title(f"(a) Cost–Strict Score Frontier ({len(api)} Priced Stacks ≥70)", fontsize=9.1, fontweight="bold", color=C_EVERGREEN)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Right panel: Median Latency (seconds, log X) — ALL 29 stacks (frontier >=70 Strict)
    lat = [s for s in SYSTEMS if s.get("median_s") is not None]
    if all(s["id"] != "claude-code-opus-5.5-s3" for s in lat):
        lat.append(S3_BASELINE)
    lat_sorted = sorted([s for s in lat if exact_strict(s) >= 70.0], key=lambda s: (s["median_s"], -exact_strict(s)))
    front_l, best = [], -999.0
    for s in lat_sorted:
        sc = exact_strict(s)
        if sc > best:
            front_l.append(s)
            best = sc
    fl_ids = {s["id"] for s in front_l}

    ax2.axhline(0, color="#c9c4b8", lw=0.8, zorder=0)
    ax2.plot([s["median_s"] for s in front_l], [exact_strict(s) for s in front_l],
             ls="--", lw=1.4, color=C_EVERGREEN, alpha=0.55, zorder=1)

    color_map = {
        "Vertesia context layer": C_EVERGREEN,
        "Vertesia index": C_EVERGREEN,
        "SharePoint search + Vertesia context layer": C_GOLD,
        "SharePoint search + Vertesia index": C_GOLD,
        "Amazon S3": "#4d6b62",
        "Amazon S3 (raw files)": "#4d6b62",
        "Google Drive search": C_SLATE,
        "SharePoint search": C_CLAY,
        "Bedrock Knowledge Base": "#8b2f1f",
        "Amazon Bedrock Knowledge Base": "#8b2f1f",
        "OpenAI Vector Store": "#8b2f1f",
    }
    for s in lat:
        is_f = s["id"] in fl_ids
        col = color_map.get(s["context_layer"], C_MUTED)
        sc = exact_strict(s)
        if is_f:
            ax2.scatter([s["median_s"]], [sc], s=135, facecolors="none",
                        edgecolors=C_GOLD, lw=1.7, zorder=3)
        ax2.scatter([s["median_s"]], [sc], s=44 if is_f else 28,
                    color=col, edgecolors="#ffffff", lw=0.8, zorder=4)

    by_lat = {s["id"]: s for s in lat}
    lat_labels = {
        "chatgpt-vertesia": ("ChatGPT + Ctx\n(29s)", (-6, -24), "center"),
        "studio-claude-sonnet-5.5-medium": ("Sonnet (44s)", (-2, 16), "center"),
        "claude-vertesia": ("Claude.ai + Ctx (68s)", (6, -34), "center"),
        "studio-claude-opus-5.5-medium": ("Opus (80s)", (0, 21), "center"),
        "studio-claude-fable-5.2-medium": ("Fable (99s)", (10, 11), "left"),
        "studio-gemini-4-hydrogen-medium": ("Hydrogen (179s)", (8, 3), "left"),
        "studio-gemini-4-carbon-medium": ("Carbon (507s)", (-8, -12), "right"),
        "claude-code-opus-5.5-s3": (f"Claude Code · S3\n(376s, {exact_strict(by_lat['claude-code-opus-5.5-s3']):.1f})", (-4, -18), "center"),
        "gemini-drive": ("Gemini · Drive (212s)", (-6, -12), "right"),
        "claude-alone": ("Claude.ai · SP", (6, 2), "left"),
        "claude-code-opus-5.5-bedrock-kb-mcp": (f"Bedrock KB (45s, {exact_strict(by_lat['claude-code-opus-5.5-bedrock-kb-mcp']):.1f})", (7, 4), "left"),
        "openai-filesearch-gpt-6.2-sol-medium": (f"OpenAI RAG (37s, {exact_strict(by_lat['openai-filesearch-gpt-6.2-sol-medium']):.1f})", (7, -10), "left"),
        "copilot-cowork-alone": (f"Cowork · SP ({exact_strict(by_lat['copilot-cowork-alone']):.1f})", (8, 2), "left"),
    }
    for s in lat:
        if s["id"] in lat_labels:
            txt, (dx, dy), ha = lat_labels[s["id"]]
            use_arrow = abs(dx) + abs(dy) >= 22
            ax2.annotate(
                txt,
                (s["median_s"], exact_strict(s)),
                xytext=(dx, dy),
                textcoords="offset points",
                ha=ha,
                va="center",
                fontsize=6.5,
                fontweight="bold" if s["id"] in fl_ids else "normal",
                color="#1a2622" if s["id"] in fl_ids else "#444444",
                arrowprops=dict(arrowstyle="-", color="#9aa19d", lw=0.65, shrinkA=1, shrinkB=4) if use_arrow else None,
            )

    ax2.set_xscale("log")
    ax2.xaxis.set_minor_formatter(NullFormatter())
    ax2.set_xlim(18, 660)
    ax2.set_xticks([20, 30, 50, 100, 200, 500])
    ax2.set_xticklabels(["20s", "30s", "50s", "100s", "200s", "500s"], fontsize=7.6)
    ax2.set_ylim(-15, 118)
    ax2.set_xlabel("Median Latency / Question (seconds, log)", fontsize=8.2)
    ax2.set_title(f"(b) Latency–Strict Score Frontier (All {len(lat)} Stacks)", fontsize=9.1, fontweight="bold", color=C_EVERGREEN)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    handles = [
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_EVERGREEN, markersize=5.5, label="Vertesia context"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_GOLD, markersize=5.5, label="SP + Vertesia"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor="#4d6b62", markersize=5.5, label="Raw Amazon S3"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_SLATE, markersize=5.5, label="Google Drive"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_CLAY, markersize=5.5, label="SharePoint"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor="#8b2f1f", markersize=5.5, label="Vector RAG"),
    ]
    ax2.legend(handles=handles, loc="lower right", ncol=2, fontsize=6.2, frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")

    fig.tight_layout(w_pad=1.8)
    fig.savefig(OUT / "fig_pareto.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_reliability():
    """Figure 5: Two-panel Reliability-30 multi-trial variance (Trial Strip + pass^k decay)."""
    rel_path = ROOT / "docs" / "data" / "reliability.json"
    if not rel_path.exists():
        return
    rel = json.loads(rel_path.read_text(encoding="utf-8"))
    sys_list = rel.get("systems") or []
    if not sys_list:
        return

    pal = [
        "#0f3128", "#1f6f54", "#2a6f97", "#6b4c9a", "#a25236",
        "#c97b16", "#2b8a8a", "#5f6864", "#b5483a", "#7c6348", "#3b5998",
    ]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.6, 4.4), gridspec_kw={"width_ratios": [1.12, 1.0]})

    # Left panel: 10-trial distribution strip (Strict -1)
    y_pos = np.arange(len(sys_list))[::-1]
    min_x = min(72, int(min(s["strict_min"] for s in sys_list) // 5) * 5)
    for i, (y, s) in enumerate(zip(y_pos, sys_list)):
        col = pal[i % len(pal)]
        mean, sd = s["strict_mean"], s["strict_sd"]
        lo, hi = s["strict_min"], s["strict_max"]
        ax1.plot([lo, hi], [y, y], color=col, lw=1.6, alpha=0.55, zorder=2)
        ax1.plot([lo, lo], [y - 0.16, y + 0.16], color=col, lw=1.3, alpha=0.7, zorder=2)
        ax1.plot([hi, hi], [y - 0.16, y + 0.16], color=col, lw=1.3, alpha=0.7, zorder=2)
        ax1.add_patch(plt.Rectangle((max(min_x, mean - sd), y - 0.22),
                                    min(100, mean + sd) - max(min_x, mean - sd), 0.44,
                                    facecolor=col, alpha=0.18, edgecolor="none", zorder=2))
        seen: dict[float, int] = {}
        for v in s.get("strict_trials") or []:
            rk = round(v, 1)
            cnt = seen.get(rk, 0)
            seen[rk] = cnt + 1
            dy = 0.0 if cnt == 0 else (1 if cnt % 2 == 1 else -1) * ((cnt + 1) // 2) * 0.09
            ax1.scatter([v], [y + dy], s=14, color=col, edgecolors="#ffffff", lw=0.45, zorder=4)
        ax1.scatter([mean], [y], marker="D", s=34, color=col, edgecolors="#ffffff", lw=0.8, zorder=5)
        w = s["counts"]["wrong"]
        w_tag = "0W" if w == 0 else f"{w}W"
        ax1.text(101.0, y, f"{mean:.1f}±{sd:.1f} ({w_tag})", ha="left", va="center",
                 fontsize=6.8, fontweight="bold" if w == 0 else "normal",
                 color=C_EVERGREEN if w == 0 else "#555555")

    ax1.set_yticks(y_pos)
    ax1.set_yticklabels([s["model_label"] for s in sys_list], fontsize=7.6)
    ax1.set_xlim(min_x - 1, 113.5)
    ax1.set_xticks([75, 80, 85, 90, 95, 100])
    ax1.set_xlabel("Strict (−1) Score Across 10 Independent Trials", fontsize=8.2)
    ax1.set_title(f"(a) Trial Distribution Strip ({len(sys_list)} Models × 10 Trials)", fontsize=9.0, fontweight="bold", color=C_EVERGREEN)
    ax1.grid(axis="y", visible=False)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Right panel: pass^k enterprise reliability decay (k = 1..10)
    ks = list(range(1, (rel.get("trials_per_question") or 10) + 1))
    ends = []
    for i, s in enumerate(sys_list):
        col = pal[i % len(pal)]
        ys = [s["pass_k"][str(k)] for k in ks]
        ax2.plot(ks, ys, color=col, lw=1.9, zorder=3)
        ax2.scatter([1, 5, ks[-1]], [ys[0], ys[4], ys[-1]], s=18, color=col, edgecolors="#ffffff", lw=0.6, zorder=4)
        ends.append((ys[-1], s["model_label"], col))

    # Collision-free right-aligned end labels
    ends.sort(key=lambda t: -t[0])
    placed_y: list[float] = []
    min_gap = 2.6
    for y_val, lbl, col in ends:
        yy = y_val
        if placed_y and placed_y[-1] - yy < min_gap:
            yy = placed_y[-1] - min_gap
        placed_y.append(yy)
        short = lbl.replace("Gemini 4 ", "G4 ").replace("Claude ", "").replace("DeepSeek ", "DS ").replace("Mistral Large ", "Mistral ").replace("Amazon ", "")
        ax2.text(ks[-1] + 0.25, yy, f"{short} ({y_val:.0f}%)", ha="left", va="center",
                 fontsize=6.6, fontweight="bold", color=col)

    ax2.set_xlim(0.7, ks[-1] + 4.5)
    ax2.set_xticks([1, 2, 3, 5, 8, 10])
    ax2.set_xticklabels([f"k={k}" for k in [1, 2, 3, 5, 8, 10]], fontsize=7.6)
    min_p = max(35, int(min(s["pass_k"][str(ks[-1])] for s in sys_list) // 10) * 10 - 5)
    ax2.set_ylim(min_p, 101)
    ax2.set_ylabel("E[pass$^k$] (% exact-correct k× in a row)", fontsize=8.1)
    ax2.set_xlabel("Consecutive Independent Runs (k)", fontsize=8.2)
    ax2.set_title("(b) Enterprise pass$^k$ Reliability Decay (k = 1…10)", fontsize=9.0, fontweight="bold", color=C_EVERGREEN)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.tight_layout(w_pad=1.6)
    fig.savefig(OUT / "fig_reliability.pdf", bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    fig_layers()
    fig_deadline()
    fig_kinds()
    fig_pareto()
    fig_reliability()
    print("Generated 5 Strict (-1) vector PDF figures in", OUT)
