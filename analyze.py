"""Анализ энергопотребления и сравнение последовательной и параллельной обработки.

Python 3.11+, только стандартная библиотека. Запуск: python analyze.py
Результаты: results/summary.json, hourly.csv, monthly.csv, benchmark.csv.
"""

import argparse
import csv
import hashlib
import json
import math
import multiprocessing
import os
import platform
import statistics
import sys
import time
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path


ROOT = Path(__file__).resolve().parent
URL = ("https://archive.ics.uci.edu/static/public/235/"
       "individual+household+electric+power+consumption.zip")
COLUMNS = ["Global_active_power", "Global_reactive_power", "Voltage",
           "Global_intensity", "Sub_metering_1", "Sub_metering_2", "Sub_metering_3"]


def prepare_data(path):
    """Скачать исходный архив UCI, если локального TXT еще нет."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    archive = path.parent / "household_power_consumption.zip"
    if not archive.exists():
        print("Downloading the UCI dataset...", flush=True)
        urllib.request.urlretrieve(URL, archive)
    with zipfile.ZipFile(archive) as z:
        with z.open("household_power_consumption.txt") as source, path.open("wb") as target:
            import shutil
            shutil.copyfileobj(source, target)


def empty_stats():
    return {"rows": 0, "valid": 0, "missing": 0, "invalid": 0,
            "sums": [0.0] * 7, "squares": [0.0] * 7, "cross_y": [0.0] * 7,
            "hour_count": [0] * 24, "hour_sum": [0.0] * 24,
            "month_count": [0] * 12, "month_sum": [0.0] * 12,
            "missing_month": [0] * 12, "total_month": [0] * 12,
            "min_power": math.inf, "max_power": -math.inf,
            "first": None, "last": None}


def scan_segment(task):
    """Map: читать свой байтовый диапазон построчно, вернуть только агрегаты.

    Строка принадлежит диапазону, если ее первый байт находится внутри него.
    Сдвиг к следующей полной строке исключает дублирование и потерю записей.
    """
    filename, start, end = task
    s = empty_stats()
    with open(filename, "rb") as f:
        if start == 0:
            f.readline()  # заголовок
        else:
            f.seek(start - 1)
            if f.read(1) != b"\n":
                f.readline()
        while f.tell() < end:
            line = f.readline()
            if not line:
                break
            s["rows"] += 1
            fields = line.strip().split(b";")
            if len(fields) != 9:
                s["invalid"] += 1
                continue
            try:
                month = int(fields[0].split(b"/")[1]) - 1
                hour = int(fields[1][:2])
                if not (0 <= month < 12 and 0 <= hour < 24):
                    raise ValueError("Invalid timestamp")
            except (ValueError, IndexError):
                s["invalid"] += 1
                continue
            stamp = (fields[0] + b" " + fields[1]).decode("ascii")
            if s["first"] is None:
                s["first"] = stamp
            s["last"] = stamp
            s["total_month"][month] += 1
            if any(v in (b"", b"?") for v in fields[2:]):
                s["missing"] += 1
                s["missing_month"][month] += 1
                continue
            try:
                values = [float(v) for v in fields[2:]]
                if not all(math.isfinite(v) for v in values):
                    raise ValueError("Non-finite value")
            except ValueError:
                s["invalid"] += 1
                continue
            s["valid"] += 1
            y = values[0]
            for i, x in enumerate(values):
                s["sums"][i] += x
                s["squares"][i] += x * x
                s["cross_y"][i] += x * y
            s["hour_count"][hour] += 1
            s["hour_sum"][hour] += y
            s["month_count"][month] += 1
            s["month_sum"][month] += y
            s["min_power"] = min(s["min_power"], y)
            s["max_power"] = max(s["max_power"], y)
    return s, os.getpid()


def merge(parts):
    """Reduce: сложить локальные счетчики, суммы и произведения."""
    result = empty_stats()
    for s in parts:
        for key in ("rows", "valid", "missing", "invalid"):
            result[key] += s[key]
        for key in ("sums", "squares", "cross_y", "hour_count", "hour_sum",
                    "month_count", "month_sum", "missing_month", "total_month"):
            result[key] = [a + b for a, b in zip(result[key], s[key])]
        result["min_power"] = min(result["min_power"], s["min_power"])
        result["max_power"] = max(result["max_power"], s["max_power"])
        if result["first"] is None and s["first"] is not None:
            result["first"] = s["first"]
        if s["last"] is not None:
            result["last"] = s["last"]
    return result


def execute(tasks, workers):
    begin = time.perf_counter()
    if workers == 1:
        results = [scan_segment(task) for task in tasks]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(scan_segment, tasks))
    s = merge([item[0] for item in results])
    elapsed = time.perf_counter() - begin
    return s, elapsed, len({item[1] for item in results})


def calculate(s):
    n = s["valid"]
    correlations = {}
    for i in range(1, 7):
        numerator = n * s["cross_y"][i] - s["sums"][i] * s["sums"][0]
        denominator = math.sqrt((n * s["squares"][i] - s["sums"][i] ** 2)
                                * (n * s["squares"][0] - s["sums"][0] ** 2))
        correlations[COLUMNS[i]] = numerator / denominator if denominator else None
    total_kwh = s["sums"][0] / 60
    sub_kwh = [v / 1000 for v in s["sums"][4:]]
    return {"correlations_with_power": correlations,
            "means": dict(zip(COLUMNS, [v / n for v in s["sums"]])),
            "total_observed_energy_kwh": total_kwh,
            "channel_energy_kwh": sub_kwh,
            "channel_shares_pct": [100 * v / total_kwh for v in sub_kwh],
            "other_share_pct": 100 * (1 - sum(sub_kwh) / total_kwh),
            "missing_pct": 100 * s["missing"] / s["rows"]}


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "household_power_consumption.txt")
    parser.add_argument("--out", type=Path, default=ROOT / "results")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-workers", type=int, default=4)
    parser.add_argument("--segments", type=int, default=16)
    args = parser.parse_args()
    if min(args.repeats, args.max_workers, args.segments) < 1:
        parser.error("repeats, max-workers and segments must be positive")
    prepare_data(args.data)
    args.out.mkdir(parents=True, exist_ok=True)
    size = args.data.stat().st_size
    tasks = [(str(args.data.resolve()), size * i // args.segments,
              size * (i + 1) // args.segments) for i in range(args.segments)]
    cap = min(args.max_workers, os.cpu_count() or 1, args.segments)
    worker_counts = sorted({1, min(2, cap), cap})
    # Прогрев чтения и интерпретатора не входит в измерения.
    print("Warmup and partition check...", flush=True)
    reference, _, _ = execute(tasks, 1)
    whole, _, _ = execute([(str(args.data.resolve()), 0, size)], 1)
    assert all(reference[k] == whole[k] for k in ("rows", "valid", "missing", "invalid"))
    for key in ("sums", "squares", "cross_y", "hour_sum", "month_sum"):
        assert all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)
                   for a, b in zip(reference[key], whole[key])), key
    assert reference["rows"] == reference["valid"] + reference["missing"] + reference["invalid"]
    assert sum(reference["hour_count"]) == reference["valid"]
    assert sum(reference["month_count"]) == reference["valid"]
    measurements = []
    for repeat in range(args.repeats):
        # Меняем порядок режимов, чтобы один режим не был всегда первым.
        shift = repeat % len(worker_counts)
        order = worker_counts[shift:] + worker_counts[:shift]
        for workers in order:
            actual, elapsed, pids = execute(tasks, workers)
            assert actual == reference, "Sequential/parallel mismatch"
            record = {"repeat": repeat + 1, "workers": workers,
                      "seconds": elapsed, "distinct_pids": pids}
            measurements.append(record)
            print(f"repeat={repeat + 1} workers={workers} time={elapsed:.4f}s "
                  f"pids={pids} match=True", flush=True)
    medians = {p: statistics.median(r["seconds"] for r in measurements if r["workers"] == p)
               for p in worker_counts}
    benchmarks = [{"workers": p, "median_seconds": medians[p],
                   "speedup": medians[1] / medians[p],
                   "efficiency_pct": 100 * medians[1] / medians[p] / p}
                  for p in worker_counts]
    with args.data.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    summary = {"source_url": URL, "file_bytes": size, "sha256": digest,
               "python": sys.version, "platform": platform.platform(),
               "cpu": platform.processor(), "logical_cpus": os.cpu_count(),
               "segments": args.segments, "repeats": args.repeats,
               "checks": {"partition_vs_whole": True, "parallel_vs_sequential": True,
                          "counts_consistent": True},
               "stats": reference, "analysis": calculate(reference),
               "benchmark": benchmarks, "raw_measurements": measurements}
    (args.out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(args.out / "hourly.csv", ["hour", "valid_count", "mean_power_kw"],
              [(i, n, reference["hour_sum"][i] / n if n else "")
               for i, n in enumerate(reference["hour_count"])])
    write_csv(args.out / "monthly.csv", ["month", "valid_count", "mean_power_kw", "missing_count", "total_count"],
              [(i + 1, n, reference["month_sum"][i] / n if n else "",
                reference["missing_month"][i], reference["total_month"][i])
               for i, n in enumerate(reference["month_count"])])
    write_csv(args.out / "benchmark.csv", list(measurements[0]),
              [list(r.values()) for r in measurements])
    print(json.dumps({"rows": reference["rows"], "valid": reference["valid"],
                      "analysis": summary["analysis"], "benchmark": benchmarks},
                     ensure_ascii=False, indent=2))
    print(f"Saved: {args.out}")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
