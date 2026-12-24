from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from demo import replay
from server import handler_for
from store import Store


def event(identifier, ts, service="api", ok=True, latency=20):
    return {"id": identifier, "ts": ts, "service": service, "ok": ok, "latency_ms": latency}


class WindowWatchTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.db"
        self.store = Store(self.path)

    def test_watermark_boundary_and_reopen(self):
        result = self.store.ingest([
            event("first", 121), event("new", 269), event("delayed", 122, ok=False, latency=40),
            event("advance", 270), event("expired", 123), event("new", 99999),
        ])
        self.assertEqual(result, {"accepted": 4, "late": 1, "duplicate": 1})
        snapshot = Store(self.path).snapshot("api")
        self.assertEqual(snapshot["watermark"], 180)
        newest, oldest = snapshot["windows"]
        self.assertFalse(newest["final"])
        self.assertTrue(oldest["final"])
        self.assertEqual((oldest["requests"], oldest["errors"]), (2, 1))
        self.assertEqual((oldest["mean_ms"], oldest["latency_max"]), (30, 40))

    def test_invalid_batch_has_no_side_effects(self):
        for invalid in [event("second", True), event("second", 20, latency=float("nan"))]:
            with self.assertRaises(ValueError):
                self.store.ingest([event("first", 0), invalid])
        self.assertEqual(self.store.snapshot()["windows"], [])

    def test_service_list_includes_services_outside_recent_windows(self):
        self.assertEqual(self.store.snapshot()["services"], [])
        self.store.ingest([event("archive", 0, service="archive")])
        self.store.ingest([event(str(minute), minute * 60) for minute in range(1, 181)])
        self.store.ingest([event("expired", 0, service="late-only")])

        snapshot = Store(self.path).snapshot("api")
        self.assertEqual(snapshot["services"], ["api", "archive"])
        self.assertEqual(len(snapshot["windows"]), 180)
        self.assertTrue(all(window["service"] == "api" for window in snapshot["windows"]))

    def test_concurrent_retry_counts_once(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(
                self.store.ingest, [[event("shared-id", 120)]] * 24,
            ))
        self.assertEqual(sum(result["accepted"] for result in results), 1)
        self.assertEqual(self.store.snapshot()["counts"]["duplicate"], 23)

    def test_demo_has_incident_and_replays_without_changing_windows(self):
        first = replay(self.store)
        before = self.store.snapshot()
        second = replay(self.store)
        self.assertGreater(first["late"], 0)
        self.assertEqual(second["accepted"], 0)
        self.assertEqual(second["late"], 0)
        self.assertEqual(before["windows"], self.store.snapshot()["windows"])
        checkout = self.store.snapshot("checkout")["windows"]
        self.assertTrue(all(row["service"] == "checkout" for row in checkout))
        self.assertGreater(max(row["mean_ms"] for row in checkout), 400)
        self.assertLess(min(row["mean_ms"] for row in checkout), 130)

    def test_http_ingestion_and_dashboard(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.store)) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                root = f"http://127.0.0.1:{server.server_port}"
                with urlopen(root) as response:
                    self.assertIn(b"Stream observatory", response.read())
                malformed = Request(
                    root + "/api/events", data=b"[", headers={"Content-Type": "application/json"}
                )
                with self.assertRaises(HTTPError) as caught:
                    urlopen(malformed)
                self.assertEqual(caught.exception.code, 400)
                request = Request(
                    root + "/api/events", data=json.dumps([event("valid", 120)]).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(request) as response:
                    self.assertEqual(json.load(response)["accepted"], 1)
                with urlopen(root + "/api/windows?service=api") as response:
                    self.assertEqual(json.load(response)["windows"][0]["requests"], 1)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
