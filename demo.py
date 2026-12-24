"""Deterministic fixture with a checkout incident, duplicates and late arrivals."""

from datetime import datetime, timezone
from random import Random

from store import MAX_BATCH


def events(minutes=30):
    random = Random(24)
    start = int(datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc).timestamp())
    first = None
    for minute in range(minutes):
        arrivals = []
        for service, baseline in (("gateway", 42), ("catalog", 75), ("checkout", 106)):
            incident = service == "checkout" and 17 <= minute <= 21
            for index in range(random.randint(9, 18)):
                event = {
                    "id": f"demo:{minute}:{service}:{index}",
                    "service": service,
                    "ts": start + minute * 60 + random.randrange(60),
                    "ok": random.random() > (0.28 if incident else 0.014),
                    "latency_ms": round(max(1, random.gauss(
                        baseline + (430 if incident else 0), 40 if incident else 13
                    )), 1),
                }
                first = event if first is None else first
                arrivals.append(event)
        random.shuffle(arrivals)
        yield from arrivals
        if minute > 3 and minute % 5 == 0:
            yield first
            yield dict(first, id=f"demo:late:{minute}")


def replay(store, minutes=30):
    batch = []
    counts = dict(accepted=0, late=0, duplicate=0)
    for event in events(minutes):
        batch.append(event)
        if len(batch) == MAX_BATCH:
            for key, value in store.ingest(batch).items():
                counts[key] += value
            batch.clear()
    if batch:
        for key, value in store.ingest(batch).items():
            counts[key] += value
    return counts
