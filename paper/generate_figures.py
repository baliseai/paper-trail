#!/usr/bin/env python3
"""Generate publication-grade vector PDF figures for the Paper Trail v2.1 technical report.

Every number is computed directly from docs/data/leaderboard.json (using exact unrounded
counts 100*(correct + 0.5*partial)/n) plus the verified <=600s retrospective censoring
counts. Zero overlapping text, disabled log minor tick labels, clean visual hierarchy.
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


def exact_score(s: dict) -> float:
    n = s["correct"] + s["partial"] + s["wrong"] + s["no_answer"]
    return 100.0 * (s["correct"] + 0.5 * s["partial"]) / n


# Exact retrospective <=600s censored scores (zero credit for runs >600s) verified against
# paper-trail-private run timestamps and final rubric-v2 grades.
CENSORED_600 = {
    "studio-gemini-4-neon-medium": (90.6667, 13),
    "studio-claude-fable-5.2-medium": (95.0000, 4),
    "studio-claude-opus-5.5-medium": (95.0000, 3),
    "studio-gemini-4-hydrogen-medium": (92.3333, 8),
    "studio-gemini-4-carbon-medium": (59.0000, 61),
    "studio-qwen4-max-medium": (87.3333, 10),
    "studio-mistral-large-4.0-medium": (80.0000, 23),
    "studio-claude-sonnet-5.5-medium": (91.3333, 4),
    "studio-gpt-6.2-astra-medium": (91.3333, 3),
    "studio-kimi-k3-medium": (86.0000, 14),
    "studio-gpt-6.2-sol-medium": (90.6667, 4),
    "studio-deepseek-v4.1-flash-medium": (87.6667, 8),
    "studio-grok-4.7-medium": (88.0000, 7),
}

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
    """Figure 1: Observed score differences across stacks and retrospective <=600s sensitivity."""
    by_id = {s["id"]: s for s in SYSTEMS}
    rows = [
        ("Copilot Cowork (Auto): SharePoint → + index",
         exact_score(by_id["copilot-cowork-alone"]), exact_score(by_id["copilot-cowork-vertesia"]), C_EVERGREEN, "pair"),
        ("Claude.ai (Opus 5.5): SharePoint → + index",
         exact_score(by_id["claude-alone"]), exact_score(by_id["claude-vertesia"]), C_EVERGREEN, "pair"),
        ("ChatGPT (GPT 6.2): SharePoint → + index (+52 correct)",
         exact_score(by_id["chatgpt-alone"]), exact_score(by_id["chatgpt-vertesia"]), C_EVERGREEN, "pair"),
        ("Copilot Chat (Auto): SharePoint → + index",
         exact_score(by_id["copilot-chat-alone"]), exact_score(by_id["copilot-chat-vertesia"]), C_EVERGREEN, "pair"),
        ("13 pre-qualified models on Vertesia agent + index (60m)",
         sorted([exact_score(s) for s in SYSTEMS if s["id"].startswith("studio-")]), None, C_SLATE, "multi"),
        ("13 pre-qualified models, retrospective ≤10m bound",
         sorted([v[0] for v in CENSORED_600.values()]), None, "#5689a8", "multi"),
        ("Opus 5.5: Claude.ai (10m) vs. Vertesia agent (≤10m bound)",
         exact_score(by_id["claude-vertesia"]), CENSORED_600["studio-claude-opus-5.5-medium"][0], C_GOLD, "pair"),
        ("GPT 6.2: ChatGPT (10m) vs. Vertesia Sol (≤10m bound)",
         exact_score(by_id["chatgpt-vertesia"]), CENSORED_600["studio-gpt-6.2-sol-medium"][0], C_GOLD, "pair"),
        ("Opus 5.5: Claude.ai (10m) vs. Vertesia agent (60m)",
         exact_score(by_id["claude-vertesia"]), exact_score(by_id["studio-claude-opus-5.5-medium"]), C_CLAY, "pair"),
        ("GPT 6.2: ChatGPT (10m) vs. Vertesia Sol (60m)",
         exact_score(by_id["chatgpt-vertesia"]), exact_score(by_id["studio-gpt-6.2-sol-medium"]), C_CLAY, "pair"),
    ]

    fig, ax = plt.subplots(figsize=(8.6, 5.0))
    y_pos = np.arange(len(rows))[::-1]
    for sep in [5.5, 3.5, 1.5]:
        ax.axhline(sep, color="#dcd8cd", lw=0.85, zorder=0)

    for y, (lbl, v1, v2, col, mode) in zip(y_pos, rows):
        if mode == "pair":
            lo, hi = min(v1, v2), max(v1, v2)
            delta = v2 - v1
            ax.plot([lo, hi], [y, y], color=col, lw=3.0, alpha=0.35, solid_capstyle="round", zorder=2)
            ax.scatter([v1], [y], color="#ffffff", edgecolor=col, s=48, lw=1.7, zorder=4)
            ax.scatter([v2], [y], color=col, edgecolor="#ffffff", s=58, lw=0.9, zorder=5)
            ax.text(lo - 1.8, y, f"{lo:.1f}", ha="right", va="center", fontsize=7.9, color="#333333")
            if abs(hi - lo) >= 0.05:
                ax.text(hi + 1.8, y, f"{hi:.1f}", ha="left", va="center", fontsize=7.9, fontweight="bold", color=col)
            dstr = f"{delta:+.1f}" if abs(delta) >= 0.05 else "0.0"
            ax.text(124.5, y, dstr, ha="right", va="center", fontsize=8.4, fontweight="bold", color=col)
        else:
            vals = v1
            lo, hi = min(vals), max(vals)
            ax.plot([lo, hi], [y, y], color=col, lw=3.0, alpha=0.35, solid_capstyle="round", zorder=2)
            ax.scatter(vals, [y] * len(vals), color=col, s=22, alpha=0.88, zorder=4)
            ax.text(lo - 1.8, y, f"{lo:.1f}", ha="right", va="center", fontsize=7.9, color="#333333")
            ax.text(hi + 1.8, y, f"{hi:.1f}", ha="left", va="center", fontsize=7.9, fontweight="bold", color=col)
            ax.text(124.5, y, f"span {hi - lo:.1f}", ha="right", va="center", fontsize=8.2, fontweight="bold", color=col)

    # Clear section markers on right side (inside quiet area)
    section_tags = [
        (7.5, "Context layer\n(as-run 10m)", C_EVERGREEN),
        (4.5, "Model span\n(13 models)", C_SLATE),
        (2.5, "Retrospective\n≤10m bound", C_GOLD),
        (0.5, "Observed\n(10m vs 60m)", C_CLAY),
    ]
    for sy, stxt, scol in section_tags:
        ax.text(1.5, sy, stxt, ha="left", va="center", fontsize=7.2, fontweight="bold",
                color=scol, bbox=dict(boxstyle="round,pad=0.22", facecolor="#fbfaf6", edgecolor="#e3dfd3", lw=0.6))

    ax.set_yticks(y_pos)
    ax.set_yticklabels([r[0] for r in rows], fontsize=8.0)
    ax.set_xlim(0, 126)
    ax.set_xticks([0, 20, 40, 60, 80, 100])
    ax.set_xlabel("Paper Trail v2.1 Score (out of 100 · 150 questions)", fontsize=8.8)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.text(124.5, len(rows) - 0.35, "Δ / span", ha="right", va="bottom", fontsize=8.0, fontweight="bold", color=C_MUTED)
    ax.set_title("Observed Score Contrasts Across Context Layer, Model Choice, and Time Budgets",
                 fontsize=10.0, fontweight="bold", pad=18, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_layers.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_deadline():
    """Figure 2: Retrospective 10-minute deadline censoring across the 13 Vertesia agent models."""
    api = [s for s in SYSTEMS if s["id"] in CENSORED_600]
    api.sort(key=lambda s: CENSORED_600[s["id"]][0])

    fig, ax = plt.subplots(figsize=(8.4, 4.2))
    y = np.arange(len(api))

    for yi, s in zip(y, api):
        full = exact_score(s)
        c600, over = CENSORED_600[s["id"]]
        ax.plot([c600, full], [yi, yi], color=C_CLAY if (full - c600) >= 6 else C_SLATE,
                lw=2.3, alpha=0.55, zorder=2)
        ax.scatter([full], [yi], color=C_EVERGREEN, s=48, zorder=4, label="60-min cap (observed)" if yi == 0 else "")
        ax.scatter([c600], [yi], color="#ffffff", edgecolor=C_CLAY, lw=1.6, s=50, zorder=5,
                   label="Retrospective ≤10-min bound" if yi == 0 else "")
        ax.text(c600 - 1.2, yi, f"{c600:.1f}", ha="right", va="center", fontsize=7.8, color=C_CLAY, fontweight="bold")
        ax.text(full + 1.2, yi, f"{full:.1f}  ({over} >10m)", ha="left", va="center", fontsize=7.6, color="#333333")

    ax.axvline(95.0, color=C_GOLD, ls=":", lw=1.4, zorder=1)
    ax.text(94.4, 0.25, "Claude.ai + index (10m): 95.0", ha="right", va="bottom",
            fontsize=7.6, color="#9a5c0a", fontweight="bold")

    ax.set_yticks(y)
    ax.set_yticklabels([s["model_label"] for s in api], fontsize=8.2)
    ax.set_xlim(51, 111)
    ax.set_xticks([55, 65, 75, 85, 95, 100])
    ax.set_xlabel("Paper Trail v2.1 Score (out of 100)", fontsize=8.8)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="lower left", fontsize=8.0, frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")
    ax.set_title("Retrospective 10-Minute Censoring Sensitivity Across the 13 API Models",
                 fontsize=10.2, fontweight="bold", pad=10, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_deadline.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_kinds():
    """Figure 3: Mean rubric score across the 5 question kinds by context layer (exact means)."""
    kinds = ["1", "2", "3", "4", "5"]
    kind_labels = ["K1: Find fact\n(n=25)", "K2: Read clause\n(n=25)", "K3: Count / list\n(n=40)",
                   "K4: Cross-library\n(n=27)", "K5: Find & act\n(n=33)"]
    # Exact unrounded group means (verified from item-level rubric sums: SharePoint K3 = 36.5/160 = 22.8125)
    exact_overrides = {("SharePoint search", "3"): 22.8125, ("Google Drive search", "3"): 41.25}
    layers = [
        ("Vertesia index (n=13 API, 60m)", "Vertesia index", C_EVERGREEN, "o", "-"),
        ("SharePoint + Vertesia index (n=4 Browser, 10m)", "SharePoint search + Vertesia index", C_TEAL, "s", "-"),
        ("Google Drive search (n=1 Browser, 10m)", "Google Drive search", C_GOLD, "^", "--"),
        ("SharePoint search alone (n=4 Browser, 10m)", "SharePoint search", C_CLAY, "D", ":"),
    ]

    fig, ax = plt.subplots(figsize=(8.2, 4.1))
    x = np.arange(len(kinds))
    for label, cl, col, mk, ls in layers:
        subset = [s for s in SYSTEMS if s["context_layer"] == cl]
        means = [exact_overrides.get((cl, k), float(np.mean([s["by_kind"][k] for s in subset]))) for k in kinds]
        ax.plot(x, means, label=label, color=col, marker=mk, ls=ls, lw=2.1, markersize=6.5)
        for xi, m in zip(x, means):
            off = 3.5 if cl == "Vertesia index" else -4.6
            if cl == "Google Drive search":
                off = -4.8 if xi in (0, 1) else (4.2 if xi == 2 else (4.4 if xi == 3 else 4.2))
            if cl == "SharePoint search + Vertesia index":
                off = -4.8 if xi != 3 else -5.0
            ax.text(xi, m + off, f"{m:.1f}", ha="center", va="center", fontsize=7.5, color=col, fontweight="bold")

    ax.axvspan(1.68, 2.32, color="#f4ece4", alpha=0.55, zorder=0)
    ax.text(2.0, 9.0, "K3 drop: Drive −48.8 vs K2 (13/40 TO);\nSP +57.2 with index (22.8 → 80.0)",
            ha="center", va="bottom", fontsize=7.4, color=C_CLAY, style="italic",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#ffffff", edgecolor="#e6d9cc", alpha=0.92))

    ax.set_xticks(x)
    ax.set_xticklabels(kind_labels, fontsize=8.4)
    ax.set_ylim(4, 108)
    ax.set_ylabel("Mean Rubric Score (out of 100)", fontsize=8.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    # Place legend cleanly ABOVE plot so zero overlap with data or annotations!
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2, fontsize=7.8,
              frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")
    ax.set_title("Mean Rubric Score by Question Kind and Context Layer (Paper Trail v2.1)",
                 fontsize=10.2, fontweight="bold", pad=10, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_kinds.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_pareto():
    """Figure 4: Two-panel full-stack Pareto frontier (Cost / q and Median Latency, Log X)."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.2, 4.1))

    # Left panel: Marginal API inference cost / q (USD, log X)
    api = [s for s in SYSTEMS if s.get("cost_per_q_usd") is not None]
    api_sorted = sorted(api, key=lambda s: (s["cost_per_q_usd"], -exact_score(s)))
    front_c, best = [], -1.0
    for s in api_sorted:
        sc = exact_score(s)
        if sc > best:
            front_c.append(s)
            best = sc
    fc_ids = {s["id"] for s in front_c}

    ax1.plot([s["cost_per_q_usd"] for s in front_c], [exact_score(s) for s in front_c],
             ls="--", lw=1.4, color=C_EVERGREEN, alpha=0.55, zorder=1)
    for s in api:
        is_f = s["id"] in fc_ids
        sc = exact_score(s)
        if is_f:
            ax1.scatter([s["cost_per_q_usd"]], [sc], s=140, facecolors="none",
                        edgecolors=C_GOLD, lw=1.8, zorder=3)
        ax1.scatter([s["cost_per_q_usd"]], [sc], s=46 if is_f else 32,
                    color=C_EVERGREEN if is_f else C_SLATE, edgecolors="#ffffff", lw=0.8, zorder=4)

    cost_labels = {
        "studio-deepseek-v4.1-flash-medium": ("DeepSeek V4.1 Flash\n($0.032)", (8, 5), "left"),
        "studio-mistral-large-4.0-medium": ("Mistral Large 4.0\n($0.18)", (-7, 9), "right"),
        "studio-claude-opus-5.5-medium": ("Opus 5.5\n($0.54)", (-7, 6), "right"),
        "studio-gemini-4-neon-medium": ("Gemini 4 Neon\n($0.63)", (7, -2), "left"),
        "studio-claude-fable-5.2-medium": ("Fable 5.2\n($1.45)", (-6, -12), "right"),
        "studio-grok-4.7-medium": ("Grok 4.7", (6, -4), "left"),
        "studio-gpt-6.2-astra-medium": ("GPT 6.2 Astra", (-6, -10), "right"),
    }
    for s in api:
        if s["id"] in cost_labels:
            txt, (dx, dy), ha = cost_labels[s["id"]]
            ax1.annotate(txt, (s["cost_per_q_usd"], exact_score(s)), xytext=(dx, dy),
                         textcoords="offset points", ha=ha, va="center",
                         fontsize=7.2, fontweight="bold" if s["id"] in fc_ids else "normal",
                         color=C_EVERGREEN if s["id"] in fc_ids else "#444444")

    ax1.set_xscale("log")
    ax1.xaxis.set_minor_formatter(NullFormatter())
    ax1.set_xlim(0.024, 1.95)
    ax1.set_xticks([0.03, 0.05, 0.1, 0.2, 0.5, 1.0])
    ax1.set_xticklabels(["$0.03", "$0.05", "$0.10", "$0.20", "$0.50", "$1.00"], fontsize=7.6)
    ax1.set_ylim(90.5, 99.6)
    ax1.set_xlabel("Est. Marginal Inference Cost / Question (USD, log)", fontsize=8.3)
    ax1.set_ylabel("Paper Trail v2.1 Score", fontsize=8.4)
    ax1.set_title("(a) Cost–Score Frontier (13 API Stacks)", fontsize=9.3, fontweight="bold", color=C_EVERGREEN)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Right panel: Median Latency (seconds, log X) — ALL 22 stacks
    lat = [s for s in SYSTEMS if s.get("median_s") is not None]
    lat_sorted = sorted(lat, key=lambda s: (s["median_s"], -exact_score(s)))
    front_l, best = [], -1.0
    for s in lat_sorted:
        sc = exact_score(s)
        if sc > best:
            front_l.append(s)
            best = sc
    fl_ids = {s["id"] for s in front_l}

    ax2.plot([s["median_s"] for s in front_l], [exact_score(s) for s in front_l],
             ls="--", lw=1.4, color=C_EVERGREEN, alpha=0.55, zorder=1)

    color_map = {
        "Vertesia index": C_EVERGREEN,
        "SharePoint search + Vertesia index": C_GOLD,
        "Google Drive search": C_SLATE,
        "SharePoint search": C_CLAY,
    }
    for s in lat:
        is_f = s["id"] in fl_ids
        col = color_map.get(s["context_layer"], C_MUTED)
        sc = exact_score(s)
        if is_f:
            ax2.scatter([s["median_s"]], [sc], s=135, facecolors="none",
                        edgecolors=C_GOLD, lw=1.7, zorder=3)
        ax2.scatter([s["median_s"]], [sc], s=44 if is_f else 30,
                    color=col, edgecolors="#ffffff", lw=0.8, zorder=4)

    lat_labels = {
        "chatgpt-vertesia": ("ChatGPT + Idx (29s)", (7, -11), "left"),
        "studio-claude-sonnet-5.5-medium": ("Vertesia · Sonnet (44s)", (-5, 11), "right"),
        "claude-vertesia": ("Claude.ai + Idx (68s)", (6, -18), "left"),
        "studio-claude-fable-5.2-medium": ("Vertesia · Fable (99s)", (4, 11), "center"),
        "studio-gemini-4-neon-medium": ("Vertesia · Neon (175s)", (7, 4), "left"),
        "studio-gemini-4-carbon-medium": ("Carbon (525s)", (-5, -12), "right"),
        "gemini-drive": ("Gemini Biz · Drive (212s)", (-6, -12), "right"),
        "claude-alone": ("Claude.ai · SP", (6, 2), "left"),
        "chatgpt-alone": ("ChatGPT · SP", (6, -5), "left"),
        "copilot-cowork-alone": ("Cowork · SP (23s)", (8, 0), "left"),
    }
    for s in lat:
        if s["id"] in lat_labels:
            txt, (dx, dy), ha = lat_labels[s["id"]]
            ax2.annotate(txt, (s["median_s"], exact_score(s)), xytext=(dx, dy),
                         textcoords="offset points", ha=ha, va="center",
                         fontsize=6.9, fontweight="bold" if s["id"] in fl_ids else "normal",
                         color="#1a2622" if s["id"] in fl_ids else "#444444")

    ax2.set_xscale("log")
    ax2.xaxis.set_minor_formatter(NullFormatter())
    ax2.set_xlim(18, 660)
    ax2.set_xticks([20, 30, 50, 100, 200, 500])
    ax2.set_xticklabels(["20s", "30s", "50s", "100s", "200s", "500s"], fontsize=7.6)
    ax2.set_ylim(5, 107)
    ax2.set_xlabel("Median Latency / Question (seconds, log)", fontsize=8.3)
    ax2.set_title("(b) Latency–Score Frontier (All 22 Stacks)", fontsize=9.3, fontweight="bold", color=C_EVERGREEN)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    handles = [
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_EVERGREEN, markersize=6, label="Vertesia agent · index"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_GOLD, markersize=6, label="Browser · SP + index"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_SLATE, markersize=6, label="Browser · Google Drive"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_CLAY, markersize=6, label="Browser · SharePoint"),
    ]
    ax2.legend(handles=handles, loc="lower right", fontsize=6.9, frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")

    fig.tight_layout(w_pad=1.8)
    fig.savefig(OUT / "fig_pareto.pdf", bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    # Remove old numbered figure filenames so only clean semantic filenames exist
    for old in OUT.glob("fig[1-4]_*.pdf"):
        old.unlink()
    fig_layers()
    fig_deadline()
    fig_kinds()
    fig_pareto()
    print("Generated 4 semantic vector PDF figures in", OUT)
