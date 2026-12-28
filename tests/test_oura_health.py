"""Health authorization and minimization with faked Oura responses. Never contact Oura."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import oura_link as api
import oura_health as data
from device_links import run
from storage import Store


class Health(unittest.TestCase):
    now = datetime.fromisoformat("2026-06-01T18:25:00+08:00")
    token = dict(token_type="Bearer",access_token="fake-access",refresh_token="fake-refresh",expires_in=7200)

    def setUp(self):
        self.enterContext(patch.object(api.http.client,"HTTPSConnection",side_effect=AssertionError("offline")))
        self.enterContext(patch.object(api.os,"startfile",side_effect=AssertionError("no real browser")))
        self.grant=dict(self.token, client="client",secret="secret",access="dummy",refresh="refresh",
                        mode="full",scopes=data.profiles["full"],expires=2**40)

    def test_multi_scope_redirect_and_token_with_subset(self):
        url=api.authorization("client","state","verifier","full")
        self.assertEqual(parse_qs(urlsplit(url).query)["scope"][0].split(),list(data.profiles["full"]))
        self.assertEqual(len(data.profiles["full"]),11)
        got=[]
        path="/oura/callback?state=state&code=fake&scope=heartrate+daily+personal"
        self.assertEqual(api.callback(path,"localhost:8879","state","full",got),"fake")
        self.assertEqual(got,["daily","heartrate","personal"])
        self.assertFalse(api.callback(path,"localhost:8879","state","health"))
        self.assertFalse(api.callback(path,"localhost:8879","state","sleep"))
        self.assertFalse(api.callback(path+"+other","localhost:8879","state","full"))
        for scopes in ("daily heartrate",["heartrate","daily"],"daily,heartrate"):
            with patch.object(api,"request",return_value={**self.token,"scope":scopes}),patch.object(
                    api,"browser_code",return_value=("fake",got)):
                self.assertEqual(api.connect("client","secret","full")["scopes"],["daily","heartrate"])

    def test_prefixed_oura_grants_across_consent_exchange_and_refresh(self):
        full = set(data.profiles["full"])
        scopes = ["extapi:"+k for k in sorted(full)]
        scopes[scopes.index("extapi:spo2")] = "extapi:spo2Daily"
        got = []
        url = "/oura/callback?state=s&code=fake&scope=extapi%3Adaily+extapi%3Aspo2Daily"
        self.assertEqual(api.callback(url,"localhost:8879","s","full",got),"fake")
        self.assertEqual(got,["daily","spo2"])
        for raw in [scopes, " ".join(scopes), " ".join(scopes).replace("spo2Daily","spo2")]:
            with patch.object(api,"request",return_value={**self.token,"scope":raw}):
                account=api.issue("client","secret",mode="full")
                self.assertEqual(set(account["scopes"]),full)
                refreshed=api.fresh(dict(account,expires=0),lambda grant: None)
                self.assertEqual(set(refreshed["scopes"]),full)
        self.assertEqual(api.grants("extapi:daily",["daily"]),["daily"])
        self.assertEqual(api.grants("extapi:daily daily extapi:heartrate",full),["daily","heartrate"])

    def test_prefixed_grants_still_require_permission(self):
        for raw in ["extapi:daily extapi:email","extapi:other","extapi:extapi:daily",
                    "foreign:daily","daily:extra",["daily",None], "daily extapi:", ""]:
            with self.subTest(raw=raw),self.assertRaises(api.LinkError):
                api.grants(raw,["daily"])
        with self.assertRaises(api.LinkError):
            api.grants("extapi:daily extapi:unknown",data.profiles["full"])

    def test_incomplete_response_reports_stage_without_secrets(self):
        for field,label in [("access_token","访问令牌"),("token_type","令牌类型"),("expires_in","有效期"),
                            ("refresh_token","刷新令牌"),("scope","权限")]:
            with self.subTest(field=field),patch.object(api,"request",return_value={**self.token,field:None}):
                with self.assertRaisesRegex(api.LinkError,label) as raised:
                    api.issue("client","secret",mode="full")
                self.assertNotIn("fake",str(raised.exception))
        with patch.object(api,"request",return_value={**self.token,"expires_in":"63072000","access_token":"x"*5000}):
            self.assertEqual(api.issue("client","secret")["scopes"],["daily"])

    def test_refresh_cannot_expand_or_drop_existing_restrictions_when_scope_absent(self):
        account={**self.grant,"scopes":["heartrate","daily"],"expires":0}
        updated=[]
        with patch.object(api,"request",return_value=self.token):
            a=api.fresh(account,updated.append)
            self.assertEqual(a["scopes"],["daily","heartrate"])
        with patch.object(api,"request",return_value={**self.token,"scope":"email daily"}):
            with self.assertRaises(api.LinkError):
                api.fresh(account,updated.append)
        self.assertEqual(len(updated),1)

    def test_window_minimum_fields_and_origin_guard(self):
        q=dict(data.queries("full",data.profiles["full"],self.now))
        self.assertEqual(len(q),14)
        self.assertEqual(q["daily_sleep"]["start_date"],"2026-05-26")
        self.assertEqual(q["daily_sleep"]["end_date"],"2026-06-01")
        self.assertEqual(q["heartrate"]["start_datetime"],"2026-05-25T16:00:00+00:00")
        self.assertEqual(q["enhanced_tag"]["fields"],"start_day")
        self.assertNotIn("personal_info",dict(data.queries("health",data.profiles["full"],self.now)))
        self.assertEqual(list(dict(data.queries("sleep",data.profiles["full"],self.now))),["sleep"])
        for path in ("https://example.invalid","/v2/usercollection/sleep/../personal_info","/v2/usercollection/rest_mode_period"):
            with self.assertRaises(api.LinkError):api.request(path,access="dummy")

    def test_today_is_not_lost_at_midnight_on_timestamp_routes(self):
        q=dict(data.queries("full",data.profiles["full"],self.now))
        for name in ("sleep","daily_activity","workout","session"):
            self.assertEqual(q[name]["start_date"],"2026-05-26")
            self.assertEqual(q[name]["end_date"],"2026-06-01T18:25:00+08:00")
        for name in ("daily_readiness","daily_sleep","daily_spo2","daily_stress"):
            self.assertEqual(q[name]["end_date"],"2026-06-01")
        self.assertEqual(data.date_bounds("sleep",datetime.fromisoformat("2027-01-01T00:03:05-05:00")),
            {"start_date":"2026-12-26","end_date":"2027-01-01T00:03:05-05:00"})

    def test_today_main_sleep_arrives_in_both_modes_without_nap_or_old_night(self):
        def read(path,access):
            query=parse_qs(urlsplit(path).query)
            if urlsplit(path).path!=api.SLEEP:
                return {"data":[]}
            today=datetime.fromisoformat(query["end_date"][0])
            if today.tzinfo is None or today<=datetime.fromisoformat("2026-06-01T07:30:00+08:00"):
                return {"data":[]}
            doc=dict(type="long_sleep",id="fake-main",total_sleep_duration=25200,
                     bedtime_start="2026-05-31T23:30:00+08:00",bedtime_end="2026-06-01T07:30:00+08:00")
            return {"data":[doc,dict(doc,id="nap",type="late_nap"),
                dict(doc,id="old",bedtime_start="2026-05-24T23:30:00+08:00",bedtime_end="2026-05-25T07:30:00+08:00")]}
        with patch.object(api,"request",side_effect=read):
            full=api.health(self.grant,self.fail,self.now)["nights"]
            basic=api.nights(dict(self.grant,mode="sleep",scopes=["daily"]),self.fail,self.now)
        self.assertEqual(full,basic)
        self.assertEqual(full,[dict(day="2026-06-01",start="23:30",end="07:30",minutes=420)])

    def test_health_partial_grant_denial_and_paging(self):
        calls=[]
        def response(path,access):
            calls.append(path)
            if path.startswith(api.HEALTH_BASE+"heartrate?"):
                raise api.AccessDenied("private-error")
            if path.startswith(api.HEALTH_BASE+"daily_activity?"):
                if "next_token" in path:
                    return dict(data=[dict(day="2026-06-01",steps=4786)])
                return dict(data=[],next_token="page")
            return dict(data=[])
        with patch.object(api,"request",side_effect=response):
            out=api.health({**self.grant,"scopes":["daily","heartrate"]},self.fail,self.now)
        self.assertEqual(len(calls),6)
        self.assertEqual(out["days"][-1]["steps"],4786)
        self.assertIn("heartrate",out["errors"])
        self.assertNotIn("private-error",str(out))
        self.assertFalse(any("personal_info" in c for c in calls))

    def test_minimize_private_values_and_reject_bad_samples(self):
        day="2026-06-01"
        event=dict(day=day,start_datetime="2026-06-01T10:00:00+08:00",end_datetime="2026-06-01T10:35:22+08:00")
        pages=dict(personal_info=[dict(id="sensitive",height=1.86,weight=60,email="masked@example.invalid")],
          enhanced_tag=[dict(start_day=day,comment="sensitive",custom_name="sensitive")],
          heartrate=[dict(timestamp="2026-05-31T23:00:00Z",bpm=78),dict(timestamp="2026-06-01T10:02:00Z",bpm=66),
                     dict(timestamp="2026-06-01T11:00:00Z",bpm=10),dict(timestamp="bad",bpm=92)],
          daily_stress=[dict(day=day,stress_high=1800,recovery_high=0)],daily_spo2=[dict(day=day,spo2_percentage={"average":96.8})],
          workout=[event],session=[event],ring_configuration=[dict(id="sensitive",hardware_type="or5",size=9)],
          daily_activity=[dict(day="2026-05-25",steps=1000),dict(day=day,score=True,steps=-5)],sleep=[{}])
        out=data.reduce_health(pages,{},data.profiles["full"],self.now)
        self.assertEqual(len(out["days"]),7)
        self.assertEqual(out["days"][-1],dict(day=day,stress=30,recovery=0,spo2=96.8,tags=1,pulse=66,
            pulseLow=66,pulseHigh=78,pulseTime="18:02",workoutSeconds=2122,workoutCount=1,sessionSeconds=2122,sessionCount=1))
        self.assertEqual(out["profile"],dict(ring="Oura Ring 5",size=9,height=186,weight=60,email="m•••@•••"))
        self.assertNotIn("sensitive",str(out))
        self.assertNotIn("example.invalid",str(out))
        self.assertNotIn("steps",str(out))
        self.assertNotIn("email",data.reduce_health(pages,{},["personal"],self.now)["profile"])

    def test_cancel_relink_keeps_prior_grant_and_never_returns_it(self):
        temp=self.enterContext(tempfile.TemporaryDirectory())
        db=Store(Path(temp)/"isolated.sqlite3")
        db.save({"oura":self.grant})
        req=dict(action="reconnect_oura",approved=True,mode="health")
        with patch.object(api,"connect",side_effect=api.LinkError("cancelled")) as call:
            with self.assertRaises(api.LinkError):run(req,db,self.fail)
            call.assert_not_called()
            with self.assertRaisesRegex(api.LinkError,"cancelled"):run(dict(req,confirmed=True),db,self.fail)
        self.assertEqual(db.load()["oura"]["access"],"dummy")
        safe={}
        run(dict(action="status"),db,safe.update)
        self.assertEqual(safe,dict(mode="full",oura=True,camera=False))

    def test_only_grants_persist_after_health_sync(self):
        temp=self.enterContext(tempfile.TemporaryDirectory())
        db=Store(Path(temp)/"isolated.sqlite3")
        safe={}
        with patch.object(api,"connect",return_value=self.grant),patch.object(api,"request",return_value={"email":"x@example.invalid","data":[]}):
            run(dict(action="connect_oura",mode="full",client="client",secret="dummy",approved=True),db,safe.update)
        self.assertNotIn("profile",str(db.load()))
        self.assertNotIn("example.invalid",str(db.load()))
        self.assertNotIn("dummy",json.dumps(safe))
        self.assertNotIn("example.invalid",json.dumps(safe))
        self.assertIn("profile",safe)
