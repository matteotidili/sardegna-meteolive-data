"""Regressione: MeteoHub deve funzionare anche dopo mezzanotte e mantenere quota."""
import importlib.util
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import call, patch
from zoneinfo import ZoneInfo

SCRIPT=Path(__file__).resolve().parents[1]/"scripts"/"update_meteohub.py"
SPEC=importlib.util.spec_from_file_location("meteohub_refresh_test",SCRIPT)
M=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
ROME=ZoneInfo("Europe/Rome")


def body_at(dt):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return dt.astimezone(tz) if tz else dt.replace(tzinfo=None)
    with patch.object(M,"datetime",Clock):
        return M.request_body()


def when(iso):
    return datetime.fromisoformat(iso.replace("Z","+00:00")).astimezone(ROME)


class MeteoHubRefreshTests(unittest.TestCase):
    def test_missing_dpcn_does_not_block_independent_mnw(self):
        import sys, tempfile, os
        with patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]):
            import update_meteonetwork_hub as mnw
        old=os.getcwd()
        with tempfile.TemporaryDirectory() as tmp, patch.object(mnw,"aggregate",return_value={
                "station_count":5,"generated_at":"2026-12-23T12:00:00Z","stations":[{}]*5}), \
                patch.object(mnw,"preserve_previous",side_effect=lambda d:d):
            try:
                os.chdir(tmp)
                M.process_networks(b'{"network":"mnw"}')
                self.assertFalse(M.OUT.exists())
                self.assertTrue(M.should_skip_recent_run())
            finally:
                os.chdir(old)

    def test_fast_dispatch_respects_latest_shared_timestamp_without_skipping_cycle(self):
        import json
        fixed = when("2026-12-23T17:25:41Z")
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz)
        for seconds, skip, delay in [(576, False, 24), (539, True, 0), (600, False, 0)]:
            records = [json.dumps({"checked_at": (fixed-timedelta(seconds=n)).isoformat()})
                       for n in (1200, seconds)]
            with patch.object(M, "datetime", Clock), patch.dict(M.os.environ, {"FORCE_UPDATE":"false"}), \
                    patch.object(Path, "read_text", side_effect=records), patch.object(M.time, "sleep") as pause:
                self.assertEqual(M.should_skip_recent_run(), skip)
                self.assertEqual(pause.call_args_list, [call(delay)] if delay else [])

    def test_rate_under_default_ten_per_hour(self):
        self.assertGreater(M.MIN_RUN_INTERVAL_MIN,6)
        self.assertLessEqual(M.MIN_RUN_INTERVAL_MIN,10)

    def test_combined_request_limits_both_networks_to_sardinia_at_source(self):
        body=body_at(datetime(2026,11,3,23,25,tzinfo=ROME))
        self.assertEqual(body["dataset_names"],["dpcn-sardegna","mnw"])
        self.assertEqual(body["filters"]["bounding_box"],
                         {"lonmin":7.7,"latmin":38.75,"lonmax":10.3,"latmax":41.4})
        self.assertEqual(when(body["reftime"]["from"]).strftime("%Y-%m-%d %H:%M"),
                         "2026-11-03 00:00")
        self.assertNotIn("force_obs_download",body)

    def test_first_minutes_include_previous_evening(self):
        body=body_at(datetime(2026,11,3,0,20,tzinfo=ROME))
        self.assertEqual(when(body["reftime"]["from"]).strftime("%Y-%m-%d %H:%M"),
                         "2026-11-02 21:00")
        self.assertEqual(when(body["reftime"]["to"]).strftime("%Y-%m-%d %H:%M"),
                         "2026-11-03 00:20")

    def test_near_three_am_includes_previous_evening(self):
        body=body_at(datetime(2026,11,3,2,55,tzinfo=ROME))
        self.assertEqual(when(body["reftime"]["from"]).strftime("%Y-%m-%d %H:%M"),
                         "2026-11-02 21:00")

    def test_after_three_am_starts_at_local_midnight(self):
        body=body_at(datetime(2026,11,3,3,5,tzinfo=ROME))
        self.assertEqual(when(body["reftime"]["from"]).strftime("%Y-%m-%d %H:%M"),
                         "2026-11-03 00:00")

    def test_current_afternoon_retains_daily_extremes_window(self):
        body=body_at(datetime(2026,11,3,16,25,tzinfo=ROME))
        self.assertEqual(when(body["reftime"]["from"]).strftime("%Y-%m-%d %H:%M"),
                         "2026-11-03 00:00")

    def test_outage_restart_windows_recover_from_local_midnight(self):
        midnight = datetime(2026, 11, 3, 0, 0, tzinfo=ROME)
        for minutes in (30, 60, 180, 360, 720):
            with self.subTest(outage_minutes=minutes):
                body = body_at(midnight + timedelta(minutes=minutes))
                self.assertLessEqual(when(body['reftime']['from']), midnight)

    def test_outage_restart_after_local_midnight_includes_previous_evening(self):
        body = body_at(datetime(2026, 11, 3, 0, 30, tzinfo=ROME))
        start = when(body['reftime']['from'])
        self.assertEqual(start.date().isoformat(), '2026-11-02')
        self.assertEqual(start.hour, 21)

class MeteoHubNotificationTests(unittest.TestCase):
    def test_login_turns_off_success_emails_and_verifies_before_returning(self):
        with patch.dict(M.os.environ,{"METEOHUB_USERNAME":"test-user","METEOHUB_PASSWORD":"test-password"}), \
             patch.object(M,"api",side_effect=[{"access_token":"test-token"},
                          {"notify_on_successful_request":True},b"",
                          {"notify_on_successful_request":False}]) as request:
            self.assertEqual(M.login(),"test-token")
        self.assertEqual(request.call_args_list,[
            call("POST","/auth/login",body={"username":"test-user","password":"test-password"}),
            call("GET","/auth/profile","test-token"),
            call("PATCH","/auth/profile","test-token",{"notify_on_successful_request":False},parse_json=False),
            call("GET","/auth/profile","test-token"),
        ])

    def test_already_disabled_preference_does_not_modify_profile(self):
        with patch.object(M,"api",return_value={"notify_on_successful_request":False}) as request:
            M.disable_success_notifications("test-token")
        request.assert_called_once_with("GET","/auth/profile","test-token")

    def test_no_extraction_when_preference_cannot_be_confirmed(self):
        with patch.dict(M.os.environ,{"METEOHUB_USERNAME":"test-user","METEOHUB_PASSWORD":"test-password"}), \
             patch.object(M,"should_skip_recent_run",return_value=False), \
             patch.object(M,"api",side_effect=[{"access_token":"test-token"},
                          {"notify_on_successful_request":True},b"",
                          {"notify_on_successful_request":True}]) as request:
            with self.assertRaisesRegex(RuntimeError,"nessuna estrazione avviata"):
                M.main()
        self.assertFalse(any(entry.args[1]=="/api/data" for entry in request.call_args_list))

    def test_profile_api_error_does_not_start_an_extraction(self):
        with patch.dict(M.os.environ,{"METEOHUB_USERNAME":"test-user","METEOHUB_PASSWORD":"test-password"}), \
             patch.object(M,"should_skip_recent_run",return_value=False), \
             patch.object(M,"api",side_effect=[{"access_token":"test-token"},RuntimeError("profile unavailable")]) as request:
            with self.assertRaisesRegex(RuntimeError,"profile unavailable"):
                M.main()
        self.assertFalse(any(entry.args[1]=="/api/data" for entry in request.call_args_list))

class ArchiveTest(unittest.TestCase):
    def test_split_gzip_and_repeated_file(self):
        import gzip,io,zipfile,json
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as archive:
            archive.writestr("a.json",b'{"network":"mnw"}')
            archive.writestr("b.json.gz",gzip.compress(b'[{"network":"dpcn-sardegna"}]'))
            archive.writestr("c.json",b'{"network":"mnw"}')
        self.assertEqual([json.loads(line)["network"] for line in M.unpack(buf.getvalue()).splitlines()],
                         ["mnw","dpcn-sardegna"])

class PortalRecovery(unittest.TestCase):
    def test_partial_day_and_station_identity(self):
        stamp = when("2026-12-30T10:00:00Z")
        old = {"stations":[dict(name="A",lat=39,lon=9,elev=17)]}
        def item(code,lev,tr,val):
            return dict(var=code,lev=lev,trange=tr,val=[dict(ref="2026-12-30T10:00:00",rel=1,val=val)])
        entry=dict(stat=dict(lat=39,lon=9,net="dpcn-sardegna"),prod=[
            item("B12101","103,2000,0,0","254,0,0",283.15),
            item("B13011","1,0,0,0","1,0,60",0.2)])
        payload=dict(descr={"B12101":{"unit":"K"},"B13011":{"unit":"KG/M**2"}},data=[entry,entry])
        raw=M.portal_records(payload,old,stamp)
        row=M.aggregate(raw,stamp,require_complete_rain=True)["stations"][0]
        self.assertEqual((row["name"],row["temp"],row["rain_1m"]),("A",10,0.2))
        self.assertIsNone(row["rain_today"])
        self.assertEqual(row["observation_times"]["B12101"],"2026-12-30T10:00:00Z")
        entry["stat"]["net"]="mnw"
        self.assertFalse(M.portal_records(payload,old,stamp))

if __name__=="__main__":
    unittest.main()

