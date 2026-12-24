# WindowWatch

WindowWatch is a local stream observatory for service telemetry. It accepts HTTP event batches, aggregates request counts, errors and latency into one-minute event-time windows, and shows how out-of-order events affect the dashboard. SQLite persists aggregates, the watermark, and event IDs across restarts.

## Quick start

Requires Python 3.10+ and a current browser. The server has no third-party Python dependencies.

```sh
python server.py --demo
```

Open [localhost:8000](http://127.0.0.1:8000). The demo simulates January 5, 2026 from 09:00 to 09:30 UTC. Filter to **checkout** and switch between mean latency and error rate to see an incident around 09:17–09:21. The replay includes out-of-order arrivals, expired windows, and duplicate IDs. Use `--db my-stream.db` to keep a separate database for your own events.

## Ingest telemetry

Send JSON to `POST /api/events` with `Content-Type: application/json`. Batches accept up to 1,000 records and 512 KiB. The response reports accepted, late, and duplicate counts for the batch.

```http
POST /api/events HTTP/1.1
Content-Type: application/json

[
  {"id":"req-001","service":"checkout","ts":1767603600,"latency_ms":183.2,"ok":true},
  {"id":"req-002","service":"checkout","ts":1767603610,"latency_ms":290,"ok":false}
]
```

`GET /api/windows?service=checkout` returns recent windows and global ingestion counters. Omit the service to see all services. The dashboard polls this endpoint every five seconds.

## Processing semantics

- Events are processed in array order. A successful batch commits its aggregates and deduplication state in one SQLite transaction. Replaying an ID increments the duplicate counter without changing its window.
- Windows use half-open intervals of 60 seconds aligned to Unix minutes. The global watermark is the largest accepted timestamp minus 90 seconds. When a window ends at or before the watermark, the dashboard marks it final and any new event for it counts as late.
- The watermark advances with incoming events. Idle streams can retain open windows. A far-future timestamp can close windows early, so ingest from trusted producers with synchronized clocks.
- The API returns at most 180 windows per query. SQLite retains aggregate rows and seen IDs for the life of the database. The server binds to loopback and is designed for local demos or development.

## Verify

```sh
python -m unittest discover -s tests -v
python benchmark.py
```

The benchmark generates deterministic synthetic telemetry, writes it to a fresh temporary SQLite database, and reports ingestion throughput and snapshot latency on the current machine.

### Snapshot performance on long histories

WindowWatch uses the existing `(service, start)` index to jump between distinct services.
In a local benchmark with 300,000 synthetic windows across three services, snapshot responses
matched the previous query and median response times improved as follows.

| Snapshot | Before | After |
| --- | ---: | ---: |
| All services | 28.90 ms | 4.43 ms |
| One service | 29.79 ms | 3.96 ms |

The timings measure `Store.snapshot()` directly. The service picker still lists services whose
last windows fall outside the 180 most recent windows.

Maintainer · [muradhub](https://github.com/muradhub)
