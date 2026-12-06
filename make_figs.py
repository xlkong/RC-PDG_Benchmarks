# -*- coding: utf-8 -*-
"""Generate the figures of the RC-PDG paper from measured data."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle
import numpy as np

plt.rcParams.update({
    "font.size": 8,
    "font.family": "serif",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

BLUE = "#1f4e79"; LBLUE = "#dce9f7"; GOLD = "#8a6d1a"; LGOLD = "#fdf3d8"
RED = "#a33"; GRAY = "#999999"

# ------------------------------------------------- fig_example: timeline
fig, ax = plt.subplots(figsize=(7.0, 1.75))

rows = {"$T_s$ (10 ms)": 2, "$T_e$ (20 ms)": 1, "$T_c$ (20 ms)": 0}
jobs = {  # (start, end, label)
    "$T_s$ (10 ms)": [(0, 2, "$T_s^{(0)}$"), (10, 12, "$T_s^{(1)}$"),
                      (20, 22, "$T_s^{(2)}$"), (30, 32, "$T_s^{(3)}$")],
    "$T_e$ (20 ms)": [(4, 7, "$T_e^{(0)}$"), (24, 27, "$T_e^{(1)}$")],
    "$T_c$ (20 ms)": [(10, 12, "$T_c^{(0)}$"), (30, 32, "$T_c^{(1)}$")],
}
for name, y in rows.items():
    ax.axhline(y, color="#dddddd", lw=0.5, zorder=0)
    for (a, b, lab) in jobs[name]:
        ax.add_patch(Rectangle((a, y - 0.22), b - a, 0.44, fc=LBLUE,
                               ec=BLUE, lw=1.0, zorder=2))
        ax.text((a + b) / 2, y, lab, ha="center", va="center",
                fontsize=7.2, color=BLUE, zorder=3)
    ax.text(-1.2, y, name, ha="right", va="center", fontsize=9)

def dep(x1, y1, x2, y2, color=BLUE, ls="-", rad=-0.25, label=None,
        lx=None, ly=None, crossed=False):
    arr = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>",
                          mutation_scale=7, lw=1.0, ls=ls, color=color,
                          connectionstyle=f"arc3,rad={rad}", zorder=4)
    ax.add_patch(arr)
    if label:
        ax.text(lx, ly, label, fontsize=7, style="italic", color=color,
                ha="center")
    if crossed:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + 0.28
        ax.plot([mx - 0.5, mx + 0.5], [my - 0.07, my + 0.07], color=RED,
                lw=1.4, zorder=5)
        ax.plot([mx - 0.5, mx + 0.5], [my + 0.07, my - 0.07], color=RED,
                lw=1.4, zorder=5)

# realizable instance dependences
dep(2, 2.22, 4, 1.22, label="sample $v_0$", lx=2.6, ly=1.58)
dep(7, 1.22, 10, 0.22, label="estimate (age $\\leq$ 15 ms)",
    lx=8.6, ly=0.56)
# late write at 13ms cannot affect Tc job 0
ax.axvline(13, color=RED, lw=0.9, ls=(0, (2, 2)), zorder=1)
ax.text(13.3, 2.62, "late write\n@13 ms", fontsize=7, color=RED,
        va="top")
dep(13, 2.22, 11.5, 0.26, color=RED, ls=(0, (3, 2)), rad=0.30,
    crossed=True)
# but it is overwritten by the next scheduled sample before T_e^(1)
dep(13, 2.22, 24, 1.22, color=GRAY, ls=(0, (3, 2)), rad=-0.18,
    label="overwritten", lx=20.0, ly=1.50, crossed=True)
# frame boundaries
for t in (0, 20, 30):
    ax.axvline(t, color="#bbbbbb", lw=0.7, ls=(0, (1, 2)), zorder=0)
ax.text(10, -0.78, "frame $i$", fontsize=7.5, ha="center", color="#666")
ax.text(25, -0.78, "frame $i{+}1$", fontsize=7.5, ha="center", color="#666")

ax.set_xlim(-7.5, 34); ax.set_ylim(-1.0, 2.85)
ax.set_xticks([0, 5, 10, 15, 20, 25, 30])
ax.set_xticklabels([f"{t}" for t in [0, 5, 10, 15, 20, 25, 30]],
                   fontsize=8)
ax.set_xlabel("time within schedule (ms)", fontsize=9)
ax.set_yticks([])
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
fig.tight_layout(pad=0.15)
fig.savefig("fig_example.pdf")
plt.close(fig)

# ------------------------------------------------- fig_pipeline: off/online
fig, ax = plt.subplots(figsize=(3.45, 1.25))

def box(x, y, w, h, text, fc=LBLUE, ec=BLUE, fs=6.4):
    ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h,
                 boxstyle="round,pad=0.012", fc=fc, ec=ec, lw=1.0,
                 zorder=3))
    ax.text(x, y, text, ha="center", va="center", fontsize=fs, zorder=4)

def arrow(a, b, color="#333333", rad=0.0):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=8,
                 lw=1.0, color=color, zorder=2,
                 connectionstyle=f"arc3,rad={rad}"))

# offline row
box(0.10, 0.76, 0.16, 0.16, "C source\nLLVM IR")
box(0.31, 0.76, 0.15, 0.16, "base dep.\ngraph")
box(0.53, 0.76, 0.16, 0.16, "constraint\ngeneration")
box(0.75, 0.76, 0.17, 0.16, "offline solve\ninterval/DBM/SMT")
box(0.945, 0.76, 0.10, 0.16, "RC-PDG\nsummary", fs=5.8)
arrow((0.18, 0.76), (0.235, 0.76))
arrow((0.385, 0.76), (0.45, 0.76))
arrow((0.61, 0.76), (0.665, 0.76))
arrow((0.835, 0.76), (0.895, 0.76))
# guard sources under offline
srcs = ["schedule tables", "mode logic", "validity contracts",
        "partition map"]
for i, s in enumerate(srcs):
    x = 0.115 + i * 0.255
    box(x, 0.47, 0.225, 0.11, s, fc=LGOLD, ec=GOLD, fs=6.0)
    arrow((x, 0.53), (0.53, 0.675), color=GOLD, rad=0.10)
ax.text(0.03, 0.47, "", fontsize=6)
# online row
box(0.30, 0.16, 0.22, 0.15, "context monitor\n(mode, phase, jobs,\nversions)", fs=5.8)
box(0.66, 0.16, 0.20, 0.15, "bitmap filter +\nindex lookup")
box(0.945, 0.16, 0.11, 0.15, "impact\nquery $I$", fs=5.8)
arrow((0.945, 0.68), (0.945, 0.24))
arrow((0.41, 0.16), (0.56, 0.16))
arrow((0.76, 0.16), (0.89, 0.16))
# fallback loop (label explained in caption)
arrow((0.30, 0.24), (0.53, 0.68), color=RED, rad=-0.25)
# phase labels
ax.text(0.5, 0.955, "offline (ground)", fontsize=6.6, ha="center",
        color=BLUE, weight="bold")
ax.text(0.5, 0.315, "online (on-board)", fontsize=6.6, ha="center",
        color=BLUE, weight="bold")
ax.axhline(0.36, color="#cccccc", lw=0.7, ls=(0, (4, 3)))

ax.set_xlim(0, 1.03); ax.set_ylim(0.06, 1.0)
ax.axis("off")
fig.tight_layout(pad=0.1)
fig.savefig("fig_pipeline.pdf")
plt.close(fig)

# ------------------------------------------------- fig_eval: measured
# enumeration-study measured data (prototype/results.json, 2026-11-04)
# emulated-target measured data (rtems/ run5.log, RTEMS6/QEMU LEON3,
# 19,803 queries, 2026-11-05)
# cFS measured data (cfs/ analyze_result.json, native aarch64,
# 604 queries, 2026-12-05)
fig = plt.figure(figsize=(7.0, 3.1))
gs = fig.add_gridspec(2, 2, height_ratios=[1.1, 1.0])
ax1 = fig.add_subplot(gs[0, 0]); ax2 = fig.add_subplot(gs[0, 1])
ax3 = fig.add_subplot(gs[1, 0]); ax4 = fig.add_subplot(gs[1, 1])

bm = ["PC", "MR", "SR", "DB", "StR", "FrC", "MoR", "MoC", "QB"]
r_e   = [0.167, 0.600, 0.167, 0.667, 0.571, 0.714, 0.833, 1.000, 0.444]
r_es  = [0.000, 0.000, 0.000, 0.000, 0.000, 0.000, 0.000, 1.000, 0.000]
act_i = [0.80, 0.30, 0.20, 0.10, 0.16, 0.08, 0.03, 0.00, 0.40]
act_s = [0.40, 0.30, 0.10, 0.10, 0.08, 0.08, 0.03, 0.00, 0.20]
base_i = [6, 15, 6, 6, 7, 7, 6, 6, 9]
base_s = [1, 2, 1, 1, 1, 1, 1, 1, 1]  # matches results.json summary_base_edges

x = np.arange(9); w = 0.38
ax1.bar(x - w / 2, r_e, w, color=BLUE, ec=BLUE, lw=0.4,
        label="instance level $R_E$")
ax1.bar(x + w / 2, r_es, w, color="#c9c9c9", ec="#666", lw=0.4,
        hatch="//", label="summary level $R_E^S$")
ax1.set_xticks(x); ax1.set_xticklabels(bm, fontsize=6.5, rotation=45)
ax1.set_ylabel("edge reduction", fontsize=8)
ax1.set_ylim(0, 1.12)
ax1.tick_params(axis="y", labelsize=7)
ax1.legend(fontsize=6.5, frameon=False, loc="upper left")
ax1.set_title("(a) candidate-edge reduction", fontsize=8)

ax2.bar(x - w / 2, base_i, w, color="#dddddd", ec="#999", lw=0.4,
        label="instance candidates")
ax2.bar(x - w / 2, act_i, w, color=BLUE, ec=BLUE, lw=0.4,
        label="active instance edges")
ax2.bar(x + w / 2, base_s, w, color="#c9c9c9", ec="#666", lw=0.4,
        hatch="//", label="summary candidates")
ax2.bar(x + w / 2, act_s, w, color=GOLD, ec=GOLD, lw=0.4,
        label="active summary edges")
ax2.set_xticks(x); ax2.set_xticklabels(bm, fontsize=6.5, rotation=45)
ax2.set_ylabel("edges per context", fontsize=8)
ax2.tick_params(axis="y", labelsize=7)
ax2.legend(fontsize=6, frameon=False, loc="upper right")
ax2.set_title("(b) candidates vs. active per context", fontsize=8)

# (c) emulated-target: impact-set size and active edges vs. query horizon
H = [5, 10, 15, 25, 50, 75, 100]
n_h = [2829] * 7
imp_stc = [4376, 4789, 5531, 5957, 6465, 6783, 6914]
imp_base = [6918, 6914, 6917, 6914, 6916, 6918, 6914]
act_stc = [22186, 22206, 22216, 22417, 25956, 27900, 28290]
imp_stc = [a / b for a, b in zip(imp_stc, n_h)]
imp_base = [a / b for a, b in zip(imp_base, n_h)]
act_stc = [a / b for a, b in zip(act_stc, n_h)]
xs = np.arange(len(H))
ax3b = ax3.twinx()
ax3b.set_zorder(ax3.get_zorder() - 1)   # bars behind the lines
ax3.patch.set_visible(False)
ax3b.bar(xs, act_stc, 0.55, color="#efefef", ec="#cccccc", lw=0.4,
         zorder=1)
ax3b.set_ylim(0, 14.5)
ax3b.set_ylabel("active edges (of 10)", fontsize=7.5,
                color="#888888")
ax3b.tick_params(axis="y", labelsize=7, colors="#888888")
ax3.plot(xs, imp_base, "s--", color=GRAY, lw=1.0, ms=3.5,
         label="static-PDG impact set", zorder=3)
ax3.plot(xs, imp_stc, "o-", color=BLUE, lw=1.2, ms=3.5,
         label="RC-PDG impact set", zorder=4)
ax3.set_xticks(xs)
ax3.set_xticklabels([str(h) for h in H], fontsize=7)
ax3.set_xlabel("query horizon $H$ (ms)", fontsize=7.5)
ax3.set_ylabel("impacted nodes", fontsize=8)
ax3.set_ylim(0, 3.8)
ax3.tick_params(axis="y", labelsize=7)
ax3.set_title("(c) Emulated target: precision vs. horizon "
              "(19,803 queries)", fontsize=8)
ax3.legend(fontsize=6.2, frameon=False, loc="upper left")

# (d) cFS case study: per-query impact set and retained edges
Hc = [0.1, 0.5, 1, 4, 8]          # horizon in seconds
xc = np.arange(len(Hc))
imp_c_static = [2.70] * 5
imp_c_tv = [1.43, 1.45, 1.47, 1.63, 1.64]
edge_c_t = [1.43, 1.48, 1.54, 2.03, 2.57]
edge_c_tv = [1.43, 1.48, 1.54, 2.02, 2.05]

ax4.plot(xc, imp_c_static, "s--", color=GRAY, lw=1.0, ms=3.5)
ax4.text(4.05, 2.82, "static impact set = 2.70\n(scans 78 edges/q)",
         fontsize=6, color=GRAY, va="bottom", ha="right")
ax4.plot(xc, imp_c_tv, "o-", color=BLUE, lw=1.2, ms=3.5,
         label="RC-PDG impact set")
ax4.plot(xc, edge_c_t, "d:", color="#777777", lw=1.0, ms=4, mfc="none",
         label="retained edges, temporal")
ax4.plot(xc, edge_c_tv, "d-", color=GOLD, lw=1.2, ms=4,
         label="retained edges, temporal+version")
ax4.set_xticks(xc)
ax4.set_xticklabels([str(h) for h in Hc], fontsize=7)
ax4.set_xlabel("query horizon $H$ (s)", fontsize=7.5)
ax4.set_ylabel("nodes / edges per query", fontsize=7.5)
ax4.set_ylim(0, 5.4)
ax4.tick_params(axis="y", labelsize=7)
ax4.set_title("(d) cFS: per-query precision (604 queries)",
              fontsize=8)
ax4.legend(fontsize=6, frameon=False, loc="upper left")

fig.tight_layout(pad=0.3)
fig.savefig("fig_eval.pdf")
plt.close(fig)

print("figures written")
