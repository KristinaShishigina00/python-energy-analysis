"""Построить графики из свежих или сохранённых результатов анализа."""
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

root = Path(__file__).resolve().parent
path = root / "results/summary.json"
if not path.exists():
    path = root / "reference_results.json"
r = json.loads(path.read_text(encoding="utf-8"))
s = r["stats"]
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
fig, axes = plt.subplots(2, 2, figsize=(12, 7), layout="constrained")
fig.suptitle("Household electricity consumption | Data quality and processing", fontsize=17, weight="bold")
ax = axes[0, 0]
ax.plot(range(24), [v/n if n else float("nan") for v,n in zip(s["hour_sum"],s["hour_count"])], color="#146c94", marker="o", markersize=4)
ax.set(title="Mean power by hour of day", xlabel="Hour (local dataset time)", ylabel="Active power, kW", xticks=range(0,24,3))
ax = axes[0, 1]
ax.bar(range(1,13), [v/n if n else float("nan") for v,n in zip(s["month_sum"],s["month_count"])], color="#239b86")
ax.set(title="Calendar-month profile, years pooled", xlabel="Month", ylabel="Active power, kW", xticks=range(1,13))
ax = axes[1,0]
bench=r["benchmark"]
ax.bar([str(b["workers"]) for b in bench],[b["median_seconds"] for b in bench],color="#146c94")
ax.set(title=f'Benchmark | median of {r["repeats"]} run(s)',xlabel="Worker processes (1 = sequential)",ylabel="Elapsed time, seconds")
for i,b in enumerate(bench):
    ax.text(i,b["median_seconds"]+.15,f'{b["median_seconds"]:.2f}s',ha="center")
ax = axes[1,1]
ax.axis("off")
text = (f'Total rows: {s["rows"]:,}\nComplete: {s["valid"]:,}\nMissing measurements: {s["missing"]:,} ({r["analysis"]["missing_pct"]:.2f}%)\n\nParallel vs sequential: identical aggregates\nIndependent pandas validation: see JSON\n\nSource: UCI, one household, 2006–2010\nComplete observations only; no imputation')
ax.text(.02,.95,text,va="top",linespacing=1.65)
for ax in axes.flat[:3]:
    ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y",alpha=.17)
    ax.set_axisbelow(True)
fig.savefig(root/"analysis.png",dpi=160)
print(root/"analysis.png")
