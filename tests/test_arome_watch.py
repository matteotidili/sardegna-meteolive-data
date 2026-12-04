import datetime as dt
import unittest
from pathlib import Path

from scripts.check_arome_cycle import available_leads, candidates, cycle_ready, iso, run_once, dispatch, workflow_state, head_ok
from scripts.arome_numeric_release import releases_to_delete, release_tag


UTC = dt.timezone.utc


class AromeWatchTests(unittest.TestCase):
    def test_only_checks_cycles_newer_than_published(self):
        now = dt.datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
        self.assertEqual([iso(x) for x in candidates(now, published)], [
            "2026-12-03T12:00:00Z", "2026-12-03T09:00:00Z", "2026-12-03T06:00:00Z",
        ])

    def test_cycle_starts_when_h1_exists_for_all_required_packs(self):
        seen = []
        def all_ready(url, check_size):
            seen.append((url, check_size))
            return True, "Thu, 03 Dec 2026 12:00:00 GMT"
        candidate = dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
        ready, modified = cycle_ready(candidate, all_ready)
        self.assertTrue(ready)
        self.assertEqual(len(seen), 3)
        self.assertEqual(sum(check_size for _, check_size in seen), 1)
        self.assertEqual(len(modified), 3)

    def test_lead_scan_stops_at_a_gap_in_any_package(self):
        seen = []
        def probe(url, check_size):
            seen.append(url)
            lead = int(url.split("__")[-2][:2])
            pack = url.split("/")[-2]
            return (lead != 3 or pack == "SP2"), None
        candidate = dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
        leads, _ = available_leads(candidate, probe)
        self.assertEqual(leads, [1, 2])
        self.assertEqual(len(seen), 9)  # all packs for H+1/H+2/H+3 are probed in parallel

    def test_head_ok_distinguishes_missing_grib_from_transient_http_error(self):
        import urllib.error
        from unittest.mock import patch

        url = "https://example.test/lead.grib2"
        missing = urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        with patch("scripts.check_arome_cycle.urllib.request.urlopen", side_effect=missing):
            self.assertEqual(head_ok(url, False), (False, None))

        class Response:
            status = 200
            headers = {"Content-Length": "9000000", "Last-Modified": "Fri, 04 Dec 2026 12:00:00 GMT"}
            def __enter__(self): return self
            def __exit__(self, *args): return False

        temporary = urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)
        with patch("scripts.check_arome_cycle.urllib.request.urlopen", side_effect=[temporary, Response()]) as request:
            with patch("scripts.check_arome_cycle.time.sleep"):
                self.assertEqual(head_ok(url, True), (True, Response.headers["Last-Modified"]))
            self.assertEqual(request.call_count, 2)

    def test_incomplete_pack_stops_checks_and_does_not_dispatch(self):
        seen = []
        def incomplete(url, check_size):
            seen.append(url)
            return len(seen) == 1, None
        candidate = dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
        ready, _ = cycle_ready(candidate, incomplete)
        self.assertFalse(ready)
        self.assertEqual(len(seen), 3)  # all required packs are checked concurrently

    def test_dispatches_only_new_complete_candidate(self):
        now = dt.datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
        dispatched = []
        def probe(url, check_size):
            return "/2026-12-03T06:00:00Z/" in url, "Thu, 03 Dec 2026 12:00:00 GMT"
        found = run_once(now, published, probe, False, False, lambda candidate, _through: dispatched.append(candidate))
        self.assertEqual(found, dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC))
        self.assertEqual(dispatched, [found])

    def test_dispatches_all_contiguous_available_leads_in_one_batch(self):
        now = dt.datetime(2026, 12, 4, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
        dispatched = []
        def all_ready(url, check_size):
            lead = int(url.split("__")[-2][:2])
            return lead <= 18, None
        found = run_once(now, published, all_ready, False, False,
                         lambda candidate, through: dispatched.append((candidate, through)))
        self.assertEqual(found, dt.datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
        self.assertEqual(dispatched, [(found, 18)])

    def test_partial_run_dispatches_again_only_when_a_new_contiguous_lead_exists(self):
        now = dt.datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
        staging = dt.datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
        dispatched = []
        def probe(url, check_size):
            lead = int(url.split("__")[-2][:2])
            return "/2026-12-03T09:00:00Z/" in url and lead <= 3, None
        found = run_once(now, published, probe, False, False, lambda candidate, _through: dispatched.append(candidate),
                         staging_run=staging, staging_leads=[1, 2],
                         staging_progress={staging: [1, 2]})
        self.assertEqual(found, staging)
        self.assertEqual(dispatched, [staging])

    def test_same_partial_cycle_is_not_dispatched_without_new_leads(self):
        now = dt.datetime(2026, 12, 4, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
        staging = dt.datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
        dispatched = []

        def probe(url, check_size):
            lead = int(url.split("__")[-2][:2])
            return f"/{iso(staging)}/" in url and lead <= 24, None

        found = run_once(now, published, probe, False, False,
                         lambda candidate, through: dispatched.append((candidate, through)),
                         staging_run=staging, staging_leads=list(range(1, 25)),
                         staging_progress={staging: list(range(1, 25))})
        self.assertIsNone(found)
        self.assertEqual(dispatched, [])

    def test_newer_cycle_precedes_resuming_an_older_partial_run(self):
        now = dt.datetime(2026, 12, 4, 8, 17, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
        dispatched = []
        newest = "2026-12-04T06:00:00Z"

        def probe(url, check_size):
            return f"/{newest}/" in url, None

        found = run_once(now, published, probe, False, False,
                         lambda candidate, _through: dispatched.append(candidate),
                         published_leads=[1, 2, 3, 4, 5, 6], published_complete=False)
        expected = dt.datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
        self.assertEqual(found, expected)
        self.assertEqual(dispatched, [expected])

    def test_newest_complete_cycle_wins_over_newer_partial_staging_cycle(self):
        now = dt.datetime(2026, 12, 4, 7, 0, tzinfo=UTC)
        latest_complete = dt.datetime(2026, 12, 3, 9, 0, tzinfo=UTC)
        staging = dt.datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
        older_ready = dt.datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
        dispatched = []

        def probe(url, check_size):
            lead = int(url.split("__")[-2][:2])
            if f"/{iso(staging)}/" in url:
                return lead <= 12, "Fri, 04 Dec 2026 06:00:00 GMT"
            if f"/{iso(older_ready)}/" in url:
                return True, "Fri, 04 Dec 2026 03:00:00 GMT"
            return False, None

        found = run_once(
            now, latest_complete, probe, False, False,
            lambda candidate, through: dispatched.append((candidate, through)),
            staging_run=staging,
        )
        self.assertEqual(found, older_ready)
        self.assertEqual(dispatched, [(older_ready, 51)])

    def test_active_or_recent_failed_workflow_never_dispatches_again(self):
        now = dt.datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
        for active, failed in ((True, False), (False, True)):
            called = []
            self.assertIsNone(run_once(now, published, lambda *_: (True, None), active, failed, called.append))
            self.assertEqual(called, [])

    def test_dispatch_includes_the_exact_selected_run(self):
        import json
        from unittest.mock import patch
        candidate = dt.datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
        requests = []
        class Response:
            status = 204
            def __enter__(self): return self
            def __exit__(self, *args): return False
        def fake_urlopen(request, timeout):
            requests.append((request, timeout))
            return Response()
        with patch("scripts.check_arome_cycle.urllib.request.urlopen", fake_urlopen):
            dispatch("test-token", candidate, 3)
        request, timeout = requests[0]
        self.assertEqual(json.loads(request.data), {
            "ref": "main", "inputs": {"run_time": "2026-12-03T12:00:00Z", "available_through": "3"}
        })

    def test_numeric_revision_gets_a_new_immutable_release_tag(self):
        self.assertEqual(release_tag("2026-12-03T09:00:00Z", 2), "arome-numeric-20261203T090000Z-r2")
        self.assertEqual(release_tag("2026-12-03T09:00:00Z", 1), "arome-numeric-20261203T090000Z")

    def test_release_cleanup_keeps_previous_run_not_previous_revision(self):
        tags = [
            "arome-numeric-20261203T030000Z",
            "arome-numeric-20261203T060000Z",
            "arome-numeric-20261203T090000Z",
            "arome-numeric-20261203T090000Z-r2",
        ]
        self.assertEqual(releases_to_delete(tags, "arome-numeric-20261203T090000Z-r2"), [tags[0]])

    def test_shard_tag_and_cleanup_keep_every_chunk_for_current_and_previous_run(self):
        from scripts.arome_numeric_release import shard_directory, shard_release_tag
        from pathlib import Path
        import tempfile
        current_a = shard_release_tag("2026-12-03T09:00:00Z", [1, 2, 3])
        current_b = shard_release_tag("2026-12-03T09:00:00Z", [4, 5, 6])
        prior = shard_release_tag("2026-12-03T06:00:00Z", [1, 2, 3])
        old = shard_release_tag("2026-12-03T03:00:00Z", [1, 2, 3])
        self.assertEqual(current_a, "arome-numeric-20261203T090000Z-h01-03")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(shard_directory(current_a, Path(tmp)), Path(tmp) / "arome-numeric-20261203T090000Z-h01-03")
        self.assertEqual(releases_to_delete([current_a, prior, current_b, old], current_b), [old])

    def test_release_cleanup_keeps_old_revision_as_fallback_when_new_missing(self):
        tags = [
            "arome-numeric-20261203T030000Z",
            "arome-numeric-20261203T060000Z",
            "arome-numeric-20261203T090000Z",
        ]
        self.assertEqual(releases_to_delete(tags, "arome-numeric-20261203T090000Z-r2"), tags[:1])

    def test_numeric_release_cleanup_keeps_current_and_previous_run(self):
        tags = [
            "arome-numeric-20261203T030000Z",
            "arome-numeric-20261203T060000Z",
            "arome-numeric-20261203T090000Z",
            "arome-numeric-20261203T120000Z",
        ]
        self.assertEqual(releases_to_delete(tags, "arome-numeric-20261203T120000Z"), tags[:2])

    def test_numeric_release_cleanup_keeps_two_newest_when_current_missing(self):
        tags = [
            "arome-numeric-20261203T030000Z",
            "arome-numeric-20261203T060000Z",
            "arome-numeric-20261203T090000Z",
        ]
        self.assertEqual(releases_to_delete(tags, "arome-numeric-20261203T120000Z"), tags[:1])

    def test_numeric_release_cleanup_preserves_shards_referenced_by_complete_fallback(self):
        from scripts.arome_numeric_release import numeric_release_tags
        current = "arome-numeric-20261204T030000Z-h01-03"
        prior_partial = "arome-numeric-20261203T120000Z-h01-03"
        complete = "arome-numeric-20261203T090000Z-r2"
        obsolete = "arome-numeric-20261203T060000Z-h01-03"
        manifest = {"numeric_fields": {
            "t2m": {"shards": [{
                "url": f"https://github.com/x/releases/download/{complete}/t2m.pack",
                "index_url": f"https://github.com/x/releases/download/{complete}/t2m.index.json",
            }]},
            "wind10": {"url": f"https://github.com/x/releases/download/{complete}/wind.pack"},
        }}
        self.assertEqual(numeric_release_tags(manifest), {complete})
        tags = [current, prior_partial, complete, obsolete]
        self.assertEqual(
            releases_to_delete(tags, current, numeric_release_tags(manifest)),
            [obsolete],
        )


    def test_watcher_has_scheduler_and_completion_heartbeats(self):
        workflow = Path(".github/workflows/check-arome-cycle.yml").read_text(encoding="utf-8")
        self.assertIn("cron: '*/10 * * * *'", workflow)
        self.assertIn("workflow_run:", workflow)
        self.assertIn("Aggiorna progressivamente AROME HD Mediterraneo occidentale", workflow)
        self.assertIn("Aggiorna reti MeteoHub, Aeronautica Militare ed Ecowitt", workflow)


    def test_successful_retry_clears_an_older_failed_attempt(self):
        import json
        from unittest.mock import patch

        now = dt.datetime.now(UTC)
        runs = [
            {"id": 201, "status": "completed", "conclusion": "success",
             "updated_at": (now - dt.timedelta(minutes=1)).isoformat()},
            {"id": 200, "status": "completed", "conclusion": "failure",
             "updated_at": (now - dt.timedelta(minutes=3)).isoformat()},
        ]

        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps({"workflow_runs": runs}).encode()

        with patch("scripts.check_arome_cycle.urllib.request.urlopen", return_value=Response()):
            self.assertEqual(workflow_state("test-token"), (False, False))

    def test_post_publish_watcher_ignores_its_own_active_update_run(self):
        import json
        import os
        from unittest.mock import patch

        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self):
                return json.dumps({"workflow_runs": [
                    {"id": 101, "status": "in_progress"},
                    {"id": 100, "status": "completed", "conclusion": "success"},
                ]}).encode()

        with patch.dict(os.environ, {"GITHUB_RUN_ID": "101"}), \
             patch("scripts.check_arome_cycle.urllib.request.urlopen", return_value=Response()):
            self.assertEqual(workflow_state("test-token"), (False, False))


if __name__ == "__main__":
    unittest.main()
