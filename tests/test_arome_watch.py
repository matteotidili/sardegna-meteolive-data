import datetime as dt
import unittest

from scripts.check_arome_cycle import candidates, cycle_ready, iso, run_once, dispatch
from scripts.arome_numeric_release import releases_to_delete, release_tag


UTC = dt.timezone.utc


class AromeWatchTests(unittest.TestCase):
    def test_only_checks_cycles_newer_than_published(self):
        now = dt.datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
        self.assertEqual([iso(x) for x in candidates(now, published)], [
            "2026-12-03T12:00:00Z", "2026-12-03T09:00:00Z", "2026-12-03T06:00:00Z",
        ])

    def test_cycle_requires_same_complete_probe_set_as_collector(self):
        seen = []
        def all_ready(url, check_size):
            seen.append((url, check_size))
            return True, "Thu, 03 Dec 2026 12:00:00 GMT"
        candidate = dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
        ready, modified = cycle_ready(candidate, all_ready)
        self.assertTrue(ready)
        self.assertEqual(len(seen), 9)
        self.assertEqual(sum(check_size for _, check_size in seen), 3)
        self.assertEqual(len(modified), 9)

    def test_incomplete_pack_stops_checks_and_does_not_dispatch(self):
        seen = []
        def incomplete(url, check_size):
            seen.append(url)
            return len(seen) == 1, None
        candidate = dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
        ready, _ = cycle_ready(candidate, incomplete)
        self.assertFalse(ready)
        self.assertEqual(len(seen), 2)

    def test_dispatches_only_new_complete_candidate(self):
        now = dt.datetime(2026, 12, 3, 13, 7, tzinfo=UTC)
        published = dt.datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
        dispatched = []
        def probe(url, check_size):
            return "/2026-12-03T06:00:00Z/" in url, "Thu, 03 Dec 2026 12:00:00 GMT"
        found = run_once(now, published, probe, False, False, dispatched.append)
        self.assertEqual(found, dt.datetime(2026, 12, 3, 6, 0, tzinfo=UTC))
        self.assertEqual(dispatched, [found])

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
            dispatch("test-token", candidate)
        request, timeout = requests[0]
        self.assertEqual(json.loads(request.data), {
            "ref": "main", "inputs": {"run_time": "2026-12-03T12:00:00Z"}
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
        self.assertEqual(releases_to_delete(tags, "arome-numeric-20261203T090000Z-r2"), [tags[0], tags[2]])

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


if __name__ == "__main__":
    unittest.main()
