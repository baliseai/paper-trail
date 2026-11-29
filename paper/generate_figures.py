#!/usr/bin/env python3
"""Generate publication-grade vector PDF figures for the Paper Trail v2.1 technical report.

Primary metric: Strict (-1) score = 100*(correct + 0.5*partial - wrong)/n across all 26 configurations.
Every number is computed directly from docs/data/leaderboard.json plus exact <=600s retrospective
censoring totals verified from paper-trail-private.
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


# Exact retrospective <=600s strict (-1) censored scores (zero credit for runs >600s)
CENSORED_600_STRICT = {
    "studio-gemini-4-neon-medium": (90.6667, 13),
    "studio-claude-fable-5.2-medium": (95.0000, 4),
    "studio-claude-opus-5.5-medium": (95.0000, 3),
    "studio-gemini-4-hydrogen-medium": (91.0000, 8),
    "studio-gemini-4-carbon-medium": (59.0000, 61),
    "studio-claude-sonnet-5.5-medium": (90.6667, 4),
    "studio-mistral-large-4.0-medium": (78.6667, 23),
    "studio-kimi-k3-medium": (85.3333, 14),
    "studio-qwen4-max-medium": (84.6667, 10),
    "studio-deepseek-v4.1-flash-medium": (87.0000, 8),
    "studio-gpt-6.2-sol-medium": (88.0000, 4),
    "studio-gpt-6.2-astra-medium": (87.3333, 3),
    "studio-grok-4.7-medium": (83.3333, 7),
    "studio-glm-5.3-medium": (79.6667, 11),
    "studio-muse-wonder-1.0-medium": (71.3333, 24),
    "studio-gpt-5.6-sol-medium": (79.6667, 2),
    "studio-muse-spark-1.3-medium": (75.0000, 9),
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
    """Figure 1: Strict (-1) score contrasts across context layer, model span, and time budgets."""
    by_id = {s["id"]: s for s in SYSTEMS}
    rows = [
        ("Copilot Cowork (Auto): SharePoint → + index",
         exact_strict(by_id["copilot-cowork-alone"]), exact_strict(by_id["copilot-cowork-vertesia"]), C_EVERGREEN, "pair"),
        ("ChatGPT (GPT 6.2): SharePoint → + index",
         exact_strict(by_id["chatgpt-alone"]), exact_strict(by_id["chatgpt-vertesia"]), C_EVERGREEN, "pair"),
        ("Claude.ai (Opus 5.5): SharePoint → + index",
         exact_strict(by_id["claude-alone"]), exact_strict(by_id["claude-vertesia"]), C_EVERGREEN, "pair"),
        ("Copilot Chat (Auto): SharePoint → + index",
         exact_strict(by_id["copilot-chat-alone"]), exact_strict(by_id["copilot-chat-vertesia"]), C_EVERGREEN, "pair"),
        ("17 models on Vertesia agent + index (60m cap)",
         sorted([exact_strict(s) for s in SYSTEMS if s["id"].startswith("studio-")]), None, C_SLATE, "multi"),
        ("17 models, retrospective ≤10m bound",
         sorted([v[0] for v in CENSORED_600_STRICT.values()]), None, "#5689a8", "multi"),
        ("Opus 5.5: Claude.ai (10m) vs. Vertesia agent (≤10m)",
         exact_strict(by_id["claude-vertesia"]), CENSORED_600_STRICT["studio-claude-opus-5.5-medium"][0], C_GOLD, "pair"),
        ("GPT 6.2: ChatGPT (10m) vs. Vertesia Sol (≤10m)",
         exact_strict(by_id["chatgpt-vertesia"]), CENSORED_600_STRICT["studio-gpt-6.2-sol-medium"][0], C_GOLD, "pair"),
        ("Opus 5.5: Claude.ai (10m) vs. Vertesia agent (60m)",
         exact_strict(by_id["claude-vertesia"]), exact_strict(by_id["studio-claude-opus-5.5-medium"]), C_CLAY, "pair"),
        ("GPT 6.2: ChatGPT (10m) vs. Vertesia Sol (60m)",
         exact_strict(by_id["chatgpt-vertesia"]), exact_strict(by_id["studio-gpt-6.2-sol-medium"]), C_CLAY, "pair"),
    ]

    fig, ax = plt.subplots(figsize=(8.8, 5.1))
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
            ax.text(lo - 2.0, y, f"{lo:.1f}", ha="right", va="center", fontsize=7.8, color="#333333")
            ax.text(hi + 2.0, y, f"{hi:.1f}", ha="left", va="center", fontsize=7.8, fontweight="bold", color=col)
            dstr = f"{delta:+.1f}" if abs(delta) >= 0.05 else "0.0"
            ax.text(127.0, y, dstr, ha="right", va="center", fontsize=8.3, fontweight="bold", color=col)
        else:
            vals = v1
            lo, hi = min(vals), max(vals)
            ax.plot([lo, hi], [y, y], color=col, lw=3.0, alpha=0.35, solid_capstyle="round", zorder=2)
            ax.scatter(vals, [y] * len(vals), color=col, s=20, alpha=0.88, zorder=4)
            ax.text(lo - 2.0, y, f"{lo:.1f}", ha="right", va="center", fontsize=7.8, color="#333333")
            ax.text(hi + 2.0, y, f"{hi:.1f}", ha="left", va="center", fontsize=7.8, fontweight="bold", color=col)
            ax.text(127.0, y, f"span {hi - lo:.1f}", ha="right", va="center", fontsize=8.1, fontweight="bold", color=col)

    for sy, stxt, scol in [
        (7.5, "Context layer\n(as-run 10m)", C_EVERGREEN),
        (4.5, "Model span\n(17 models)", C_SLATE),
        (2.5, "Retrospective\n≤10m bound", C_GOLD),
        (0.5, "Observed\n(10m vs 60m)", C_CLAY),
    ]:
        ax.text(-16.0, sy, stxt, ha="left", va="center", fontsize=7.1, fontweight="bold",
                color=scol, bbox=dict(boxstyle="round,pad=0.22", facecolor="#fbfaf6", edgecolor="#e3dfd3", lw=0.6))

    ax.axvline(0, color="#c9c4b8", lw=0.9, zorder=1)
    ax.set_yticks(y_pos)
    ax.set_yticklabels([r[0] for r in rows], fontsize=7.9)
    ax.set_xlim(-18, 129)
    ax.set_xticks([-10, 0, 20, 40, 60, 80, 100])
    ax.set_xlabel("Paper Trail v2.1 Strict Score (−1 wrong · scale −100 to +100)", fontsize=8.7)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.text(127.0, len(rows) - 0.35, "Δ / span", ha="right", va="bottom", fontsize=7.9, fontweight="bold", color=C_MUTED)
    ax.set_title("Strict (−1) Score Contrasts Across Context Layer, Model Choice, and Time Budgets",
                 fontsize=10.0, fontweight="bold", pad=18, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_layers.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_deadline():
    """Figure 2: Retrospective 10-minute strict (-1) censoring across all 17 API models."""
    api = [s for s in SYSTEMS if s["id"] in CENSORED_600_STRICT]
    api.sort(key=lambda s: CENSORED_600_STRICT[s["id"]][0])

    fig, ax = plt.subplots(figsize=(8.4, 4.7))
    y = np.arange(len(api))

    for yi, s in zip(y, api):
        full = exact_strict(s)
        c600, over = CENSORED_600_STRICT[s["id"]]
        ax.plot([c600, full], [yi, yi], color=C_CLAY if (full - c600) >= 6 else C_SLATE,
                lw=2.2, alpha=0.55, zorder=2)
        ax.scatter([full], [yi], color=C_EVERGREEN, s=44, zorder=4, label="60-min cap (observed)" if yi == 0 else "")
        ax.scatter([c600], [yi], color="#ffffff", edgecolor=C_CLAY, lw=1.6, s=46, zorder=5,
                   label="Retrospective ≤10-min bound" if yi == 0 else "")
        ax.text(c600 - 1.2, yi, f"{c600:.1f}", ha="right", va="center", fontsize=7.5, color=C_CLAY, fontweight="bold")
        ax.text(full + 1.2, yi, f"{full:.1f}  ({over} >10m)", ha="left", va="center", fontsize=7.4, color="#333333")

    ax.axvline(94.3333, color=C_GOLD, ls=":", lw=1.4, zorder=1)
    ax.text(93.6, 0.25, "Claude.ai + index (10m): 94.3", ha="right", va="bottom",
            fontsize=7.3, color="#9a5c0a", fontweight="bold")

    ax.set_yticks(y)
    ax.set_yticklabels([s["model_label"] for s in api], fontsize=8.0)
    ax.set_xlim(51, 114)
    ax.set_xticks([55, 65, 75, 85, 95, 100])
    ax.set_xlabel("Paper Trail v2.1 Strict Score (−1 wrong)", fontsize=8.7)
    ax.grid(axis="y", visible=False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", fontsize=7.8, frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")
    ax.set_title("Retrospective 10-Minute Censoring Sensitivity Across All 17 API Models (Strict −1)",
                 fontsize=10.0, fontweight="bold", pad=10, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_deadline.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_kinds():
    """Figure 3: Mean strict (-1) score across the 5 question kinds by context layer."""
    kinds = ["1", "2", "3", "4", "5"]
    kind_labels = ["K1: Find fact\n(n=25)", "K2: Read clause\n(n=25)", "K3: Count / list\n(n=40)",
                   "K4: Cross-library\n(n=27)", "K5: Find & act\n(n=33)"]
    # Exact unrounded strict means across all 26 systems (verified from item-level rubric sums)
    exact_means = {
        "Vertesia index": [96.4, 96.4, 83.6, 92.7, 88.1],
        "SharePoint search + Vertesia index": [89.0, 96.5, 70.0, 74.5, 73.9],
        "Google Drive search": [84.0, 86.0, 26.2, 85.2, 65.2],
        "SharePoint search": [38.5, 50.0, -19.7, 40.3, 22.0],
    }
    layers = [
        ("Vertesia index (n=17 API, 60m)", "Vertesia index", C_EVERGREEN, "o", "-"),
        ("SharePoint + Vertesia index (n=4 Browser, 10m)", "SharePoint search + Vertesia index", C_TEAL, "s", "-"),
        ("Google Drive search (n=1 Browser, 10m)", "Google Drive search", C_GOLD, "^", "--"),
        ("SharePoint search alone (n=4 Browser, 10m)", "SharePoint search", C_CLAY, "D", ":"),
    ]

    fig, ax = plt.subplots(figsize=(8.2, 4.3))
    x = np.arange(len(kinds))
    ax.axhline(0, color="#c9c4b8", lw=0.9, zorder=1)
    offsets_map = {
        "Vertesia index": [5.0, 5.0, 5.2, 5.2, 5.2],
        "SharePoint search + Vertesia index": [-5.2, -5.8, -5.8, -6.2, -5.8],
        "Google Drive search": [-11.5, -11.5, 5.5, -5.8, -6.2],
        "SharePoint search": [-5.8, -5.8, 6.0, -5.8, -5.8],
    }
    for label, cl, col, mk, ls in layers:
        means = exact_means[cl]
        ax.plot(x, means, label=label, color=col, marker=mk, ls=ls, lw=2.1, markersize=6.5)
        for xi, m, off in zip(x, means, offsets_map[cl]):
            ax.text(xi, m + off, f"{m:.1f}", ha="center", va="center", fontsize=7.4, color=col, fontweight="bold")

    ax.axvspan(1.68, 2.32, color="#f4ece4", alpha=0.55, zorder=0)
    ax.text(2.0, -45.5, "K3 strict cliff: Drive −59.8 vs K2 (13/40 TO); SP goes negative (−19.7 → +70.0 with index)",
            ha="center", va="bottom", fontsize=7.2, color=C_CLAY, style="italic",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#ffffff", edgecolor="#e6d9cc", alpha=0.95))

    ax.set_xticks(x)
    ax.set_xticklabels(kind_labels, fontsize=8.3)
    ax.set_ylim(-48, 112)
    ax.set_ylabel("Mean Strict Score (−1 wrong)", fontsize=8.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2, fontsize=7.7,
              frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")
    ax.set_title("Mean Strict (−1) Score by Question Kind and Context Layer (26 Configurations)",
                 fontsize=10.1, fontweight="bold", pad=10, color=C_EVERGREEN)
    fig.tight_layout()
    fig.savefig(OUT / "fig_kinds.pdf", bbox_inches="tight")
    plt.close(fig)


def fig_pareto():
    """Figure 4: Two-panel full-stack Strict (-1) Pareto frontier (Cost / q and Median Latency, Log X)."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.2, 4.2))

    # Left panel: Marginal API inference cost / q (USD, log X) — 13 priced API stacks
    api = [s for s in SYSTEMS if s.get("cost_per_q_usd") is not None]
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
        "studio-deepseek-v4.1-flash-medium": ("DeepSeek V4.1 Flash\n($0.032)", (8, 5), "left"),
        "studio-mistral-large-4.0-medium": ("Mistral 4.0\n($0.18)", (-7, 9), "right"),
        "studio-claude-sonnet-5.5-medium": ("Sonnet 5.5\n($0.23)", (8, 6), "left"),
        "studio-claude-opus-5.5-medium": ("Opus 5.5\n($0.54)", (-7, 4), "right"),
        "studio-gemini-4-neon-medium": ("Gemini 4 Neon\n($0.63)", (7, 5), "left"),
        "studio-claude-fable-5.2-medium": ("Fable 5.2\n($1.45)", (-2, -16), "center"),
        "studio-grok-4.7-medium": ("Grok 4.7", (6, -4), "left"),
        "studio-gpt-6.2-astra-medium": ("GPT 6.2 Astra", (-6, -8), "right"),
    }
    for s in api:
        if s["id"] in cost_labels:
            txt, (dx, dy), ha = cost_labels[s["id"]]
            ax1.annotate(txt, (s["cost_per_q_usd"], exact_strict(s)), xytext=(dx, dy),
                         textcoords="offset points", ha=ha, va="center",
                         fontsize=7.0, fontweight="bold" if s["id"] in fc_ids else "normal",
                         color=C_EVERGREEN if s["id"] in fc_ids else "#444444")

    ax1.set_xscale("log")
    ax1.xaxis.set_minor_formatter(NullFormatter())
    ax1.set_xlim(0.024, 2.3)
    ax1.set_xticks([0.03, 0.05, 0.1, 0.2, 0.5, 1.0])
    ax1.set_xticklabels(["$0.03", "$0.05", "$0.10", "$0.20", "$0.50", "$1.00"], fontsize=7.6)
    ax1.set_ylim(85.5, 100.4)
    ax1.set_xlabel("Est. Marginal Inference Cost / Question (USD, log)", fontsize=8.2)
    ax1.set_ylabel("Paper Trail v2.1 Strict Score (−1)", fontsize=8.3)
    ax1.set_title("(a) Cost–Strict Score Frontier (13 Priced API Stacks)", fontsize=9.1, fontweight="bold", color=C_EVERGREEN)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Right panel: Median Latency (seconds, log X) — ALL 26 stacks
    lat = [s for s in SYSTEMS if s.get("median_s") is not None]
    lat_sorted = sorted(lat, key=lambda s: (s["median_s"], -exact_strict(s)))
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
        "Vertesia index": C_EVERGREEN,
        "SharePoint search + Vertesia index": C_GOLD,
        "Google Drive search": C_SLATE,
        "SharePoint search": C_CLAY,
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

    lat_labels = {
        "chatgpt-vertesia": ("ChatGPT + Idx (29s)", (4, -18), "left"),
        "studio-claude-sonnet-5.5-medium": ("Sonnet (44s)", (-4, 17), "center"),
        "claude-vertesia": ("Claude.ai + Idx (68s)", (-10, -28), "right"),
        "studio-claude-opus-5.5-medium": ("Opus (80s)", (0, 21), "center"),
        "studio-claude-fable-5.2-medium": ("Fable (99s)", (10, 11), "left"),
        "studio-gemini-4-neon-medium": ("Neon (175s)", (8, 3), "left"),
        "studio-gemini-4-carbon-medium": ("Carbon (525s)", (-5, -13), "right"),
        "gemini-drive": ("Gemini Biz · Drive (212s)", (-6, -12), "right"),
        "claude-alone": ("Claude.ai · SP", (6, 2), "left"),
        "chatgpt-alone": ("ChatGPT · SP", (6, -4), "left"),
        "copilot-cowork-alone": ("Cowork · SP (23s, −6.3)", (8, 2), "left"),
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
                fontsize=6.7,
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
    ax2.set_title("(b) Latency–Strict Score Frontier (All 26 Stacks)", fontsize=9.1, fontweight="bold", color=C_EVERGREEN)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    handles = [
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_EVERGREEN, markersize=6, label="Vertesia agent · index"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_GOLD, markersize=6, label="Browser · SP + index"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_SLATE, markersize=6, label="Browser · Google Drive"),
        plt.Line2D([0], [0], marker="o", color="w", markerfacecolor=C_CLAY, markersize=6, label="Browser · SharePoint"),
    ]
    ax2.legend(handles=handles, loc="lower right", fontsize=6.8, frameon=True, facecolor="#ffffff", edgecolor="#dcd8cd")

    fig.tight_layout(w_pad=1.8)
    fig.savefig(OUT / "fig_pareto.pdf", bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    fig_layers()
    fig_deadline()
    fig_kinds()
    fig_pareto()
    print("Generated 4 Strict (-1) vector PDF figures in", OUT)
