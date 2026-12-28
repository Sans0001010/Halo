"""Pure, synthetic device responses. No user, transport or account access."""
from datetime import datetime, timedelta
import unittest
from sleep_summary import oura_nights, summaries, example_week


class SleepDetail(unittest.TestCase):
    now = datetime.fromisoformat("2026-06-21T12:00:00+08:00")

    def doc(self, age=0):
        end = self.now - timedelta(days=age, hours=5)
        return dict(id="anon", type="long_sleep", bedtime_start=(end-timedelta(hours=8)).isoformat(),
                    bedtime_end=end.isoformat(), total_sleep_duration=27000,
                    heart_rate={"items":[60]}, hrv={"items":[40]}, access_token="exclude")

    def test_minimization_window_and_main_only(self):
        d=self.doc()
        rows=oura_nights([d,d,self.doc(7),d|dict(type="late_nap"),self.doc(1)|dict(type="deleted"),
                          self.doc(2)|dict(total_sleep_duration=None)],self.now)
        self.assertEqual(rows,[dict(day="2026-06-21",start="23:00",end="07:00",minutes=450)])

    def test_cross_source_duplicates_do_not_add_time(self):
        d=self.doc()
        m=dict(id="test",start=d["bedtime_start"],end=d["bedtime_end"],duration_s=27000,
               main=True,observed_at=d["bedtime_end"])
        rows=summaries([("health",m),("oura",m|dict(id="other"))],self.now)
        self.assertEqual([r["minutes"] for r in rows],[450])

    def test_invalid_future_unknown_and_missing_timezones_rejected(self):
        for d in (self.doc(-1),self.doc()|dict(total_sleep_duration=36000),
                  self.doc()|dict(bedtime_start="2026-06-20T22:00:00")):
            with self.assertRaises(ValueError):
                oura_nights([d],self.now)
        with self.assertRaises(ValueError):
            summaries([("unknown",{})],self.now)

    def test_seven_night_demo_uses_local_dates(self):
        rows=example_week("2027-01-03")
        self.assertEqual(len(rows),7)
        self.assertEqual(rows[0]["day"],"2026-12-28")
        self.assertEqual(rows[-1]["day"],"2027-01-03")
