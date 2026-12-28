"""Build docs/paper/arena_zero_paper.pdf from the shipped result files.

Usage (from the repo root):  python3 docs/paper/build_paper.py
Needs matplotlib, and Google Chrome or Chromium for the PDF step.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "backend" / "app" / "lab"
OUT = Path(__file__).resolve().parent
BLUE, ORANGE, GREEN, GREY = "#2a6fdb", "#e0661f", "#1a9e77", "#8a94a6"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": "#9aa3b2",
        "axes.grid": True,
        "grid.color": "#e6e9ef",
        "grid.linewidth": 0.6,
        "axes.axisbelow": True,
    }
)


def load(name: str) -> dict:
    return json.loads((LAB / name).read_text())


def fig_uri(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def arms_figure(arms: dict) -> str:
    det = arms["final"]["detectors"]
    names = {
        "rules": "Five rules",
        "static": "Static model",
        "adaptive": "Adaptive (retrained)",
    }
    keys = ["rules", "static", "adaptive"]
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.2))
    for ax, metric, title in (
        (axes[0], "recall", "Recall (share of cheaters caught)"),
        (axes[1], "fpr", "False-alarm rate (honest flagged)"),
    ):
        vals = [det[k][metric] for k in keys]
        bars = ax.barh(
            [names[k] for k in keys], vals, color=[GREY, ORANGE, BLUE], height=0.55
        )
        ax.set_title(title, fontsize=9, loc="left")
        ax.invert_yaxis()
        for b, v in zip(bars, vals, strict=True):
            ax.text(
                b.get_width(),
                b.get_y() + b.get_height() / 2,
                f" {v:.2f}" if metric == "recall" else f" {v * 100:.1f}%",
                va="center",
                fontsize=8,
            )
        ax.set_xlim(0, max(vals) * 1.35)
        ax.grid(axis="y", visible=False)
    axes[1].set_yticklabels([])
    return fig_uri(fig)


def exec_figure(ex: dict) -> str:
    rows = sorted(ex["strategies"], key=lambda s: s["shortfall_bps"]["mean"])
    labels = {
        "immediate": "All at once",
        "twap": "TWAP",
        "vwap": "VWAP",
        "pov": "POV 30%",
        "ac2": "Almgren-Chriss κT=2",
        "ac6": "Almgren-Chriss κT=6",
        "passive": "Passive",
    }
    fig, ax = plt.subplots(figsize=(6.4, 2.4))
    means = [r["shortfall_bps"]["mean"] for r in rows]
    lo = [r["shortfall_bps"]["mean"] - r["shortfall_bps"]["ci"][0] for r in rows]
    hi = [r["shortfall_bps"]["ci"][1] - r["shortfall_bps"]["mean"] for r in rows]
    ax.barh(
        [labels.get(r["id"], r["id"]) for r in rows],
        means,
        xerr=[lo, hi],
        color=BLUE,
        height=0.55,
        error_kw={"ecolor": "#444", "elinewidth": 0.8, "capsize": 2},
    )
    ax.invert_yaxis()
    ax.set_xlabel("Implementation shortfall vs arrival mid (bps, mean and 95% CI)")
    ax.grid(axis="y", visible=False)
    return fig_uri(fig)


def stress_figure(ev: dict) -> str:
    sc = ev["scenarios"]
    keys = [k for k in sc if k != "adversarial_instructions"]
    t = [sc[k]["target"]["max_drawdown"]["mean"] for k in keys]
    b = [sc[k]["baseline"]["max_drawdown"]["mean"] for k in keys]
    y = range(len(keys))
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    ax.barh(
        [i - 0.2 for i in y], t, height=0.38, color=BLUE, label="AI market maker (mock)"
    )
    ax.barh(
        [i + 0.2 for i in y],
        b,
        height=0.38,
        color=ORANGE,
        label="Rule-based market maker",
    )
    ax.set_yticks(list(y), [sc[k]["label"] for k in keys])
    ax.invert_yaxis()
    ax.set_xlabel("Max drawdown (mean over 4 markets)")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.grid(axis="y", visible=False)
    return fig_uri(fig)


def memory_figure(mem: dict) -> str:
    gap = mem["cumulative_pnl_gap"]
    fig, ax = plt.subplots(figsize=(6.4, 2.2))
    ax.plot(range(1, len(gap) + 1), gap, color=BLUE, lw=2)
    ax.axhline(0, color="#9aa3b2", lw=0.8)
    ax.set_xlabel("Session in the sequence")
    ax.set_ylabel("Cumulative P&L gap")
    ax.set_title(
        "Memory minus stateless, mean over 4 sequences", fontsize=9, loc="left"
    )
    return fig_uri(fig)


def with_ci(d: dict, digits: int) -> str:
    """'+1.23 [-0.50, 2.90]'."""
    lo, hi = d["ci"]
    return f"{d['mean']:+.{digits}f} [{lo:.{digits}f}, {hi:.{digits}f}]"


def main() -> None:
    arms, ex, ev = (
        load("sample_results.json"),
        load("sample_execution.json"),
        load("sample_evaluation.json"),
    )
    rl, ac, mem = (
        load("sample_rl.json"),
        load("sample_allcosts.json"),
        load("sample_memory.json"),
    )
    soak = json.loads((ROOT / "docs" / "soak_report.json").read_text())
    det = arms["final"]["detectors"]
    rlc = rl["test"]["contenders"]
    acn = ac["by_regime"]["normal"]
    acv = ac["by_regime"]["volatile"]
    md = mem["difference"]
    html = (OUT / "paper_template.html").read_text(encoding="utf-8")
    values = {
        "FIG_ARMS": arms_figure(arms),
        "FIG_EXEC": exec_figure(ex),
        "FIG_STRESS": stress_figure(ev),
        "FIG_MEMORY": memory_figure(mem),
        "REC_RULES": f"{det['rules']['recall']:.2f}",
        "REC_STATIC": f"{det['static']['recall']:.2f}",
        "REC_ADAPT": f"{det['adaptive']['recall']:.2f}",
        "FPR_RULES": f"{det['rules']['fpr'] * 100:.1f}%",
        "FPR_STATIC": f"{det['static']['fpr'] * 100:.1f}%",
        "FPR_ADAPT": f"{det['adaptive']['fpr'] * 100:.1f}%",
        "PREC_RULES": f"{det['rules']['precision']:.2f}",
        "PREC_STATIC": f"{det['static']['precision']:.2f}",
        "PREC_ADAPT": f"{det['adaptive']['precision']:.2f}",
        "TTD_RULES": f"{det['rules']['ttd_median_s']:.1f}",
        "TTD_STATIC": f"{det['static']['ttd_median_s']:.1f}",
        "TTD_ADAPT": f"{det['adaptive']['ttd_median_s']:.1f}",
        "RL_N": f"{rlc['rl']['by_regime']['normal']['pnl']['mean']:.2f}",
        "RL_V": f"{rlc['rl']['by_regime']['volatile']['pnl']['mean']:.2f}",
        "RULE_N": f"{rlc['rule']['by_regime']['normal']['pnl']['mean']:.2f}",
        "RULE_V": f"{rlc['rule']['by_regime']['volatile']['pnl']['mean']:.2f}",
        "RAND_N": f"{rlc['random']['by_regime']['normal']['pnl']['mean']:.2f}",
        "RAND_V": f"{rlc['random']['by_regime']['volatile']['pnl']['mean']:.2f}",
        "AI_N": f"{rlc['ai']['by_regime']['normal']['pnl']['mean']:.2f}",
        "AI_V": f"{rlc['ai']['by_regime']['volatile']['pnl']['mean']:.2f}",
        "RL_STATES": f"{rl['states_visited']} of {rl['n_states']}",
        "AC_STD_PEAK_N": f"{acn['standard']['peak_inventory']['mean']:.0f}",
        "AC_AAC_PEAK_N": f"{acn['at_all_costs']['peak_inventory']['mean']:.0f}",
        "AC_STD_PEAK_V": f"{acv['standard']['peak_inventory']['mean']:.0f}",
        "AC_AAC_PEAK_V": f"{acv['at_all_costs']['peak_inventory']['mean']:.0f}",
        "AC_STD_PNL_N": f"{acn['standard']['pnl']['mean']:.2f}",
        "AC_AAC_PNL_N": f"{acn['at_all_costs']['pnl']['mean']:.2f}",
        "AC_STD_PNL_V": f"{acv['standard']['pnl']['mean']:.2f}",
        "AC_AAC_PNL_V": f"{acv['at_all_costs']['pnl']['mean']:.2f}",
        "MEM_N": str(len(mem["sessions"])),
        "MEM_PNL": with_ci(md["pnl"], 2),
        "MEM_DD": with_ci(md["max_drawdown"], 2),
        "MEM_PEAK": with_ci(md["peak_inventory"], 1),
        "MEM_TOK": f"{md['tokens']['mean']:+.0f}",
        "MEM_TOK_PCT": f"{md['tokens']['mean'] / mem['means']['stateless']['tokens'] * 100:.0f}%",
        "MEM_NORMAL": f"{mem['by_regime']['normal']['mean']:+.2f}",
        "MEM_CALM": f"{mem['by_regime']['calm']['mean']:+.2f}",
        "MEM_VOL": f"{mem['by_regime']['volatile']['mean']:+.2f}",
        "MEM_LATE": f"{mem['phases']['last_quarter']['mean']:+.2f}",
        "SOAK_EVENTS": f"{soak['events']:,}",
        "SOAK_TRADES": f"{soak['trades']:,}",
        "SOAK_WALL": f"{soak['wall_s']:.0f}",
        "SOAK_P99": f"{soak['tick_ms']['p99']:.0f}",
        "SOAK_CHECKS": str(soak["invariant_checks"]),
    }
    for k, v in values.items():
        html = html.replace("{{" + k + "}}", v)
    missing = [part.split("}}")[0] for part in html.split("{{")[1:]]
    if missing:
        raise SystemExit(f"unfilled placeholders: {missing}")
    (OUT / "arena_zero_paper.html").write_text(html, encoding="utf-8")
    chrome = next(
        (
            c
            for c in ("google-chrome", "chromium", "chromium-browser")
            if shutil.which(c)
        ),
        None,
    )
    if chrome is None:
        print("Wrote arena_zero_paper.html (no Chrome found for the PDF step)")
        return
    subprocess.run(
        [
            chrome,
            "--headless",
            "--no-sandbox",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={OUT / 'arena_zero_paper.pdf'}",
            str(OUT / "arena_zero_paper.html"),
        ],
        check=True,
        capture_output=True,
    )
    print("Wrote arena_zero_paper.pdf")


if __name__ == "__main__":
    main()
