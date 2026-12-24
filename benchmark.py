"""Measure local ingest throughput and dashboard snapshot latency."""

import argparse
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from demo import replay
from store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=600)
    args = parser.parse_args()
    if args.minutes < 1:
        parser.error("--minutes must be positive")
    with TemporaryDirectory() as directory:
        store = Store(Path(directory) / "benchmark.db")
        start = perf_counter()
        counts = replay(store, args.minutes)
        elapsed = perf_counter() - start
        samples = []
        for _ in range(50):
            start = perf_counter()
            store.snapshot()
            samples.append(perf_counter() - start)
    total = sum(counts.values())
    print(f"{total:,} events in {elapsed:.3f}s ({total / elapsed:,.0f} events/s)")
    print(f"Median snapshot: {median(samples) * 1000:.2f} ms")


if __name__ == "__main__":
    main()
