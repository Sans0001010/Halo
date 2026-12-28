"""Isolated OAuth, credential lifecycle and video tests. No external transport."""
import http.client
import json
import socket
from datetime import datetime, timedelta
from pathlib import Path
from contextlib import closing
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import device_links as links
import oura_link as oura
from storage import Store


class DeviceLinks(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db=Store(self.root/"settings.sqlite3")
        self.res=[]
        self.enterContext(patch.object(oura,"request",side_effect=AssertionError("offline only")))
        self.enterContext(patch.object(oura.os,"startfile",side_effect=AssertionError("no real browser")))

    def act(self,op,approval=True,**kw):
        links.run(dict(action=op,approved=approval,**kw),self.db,lambda **k:self.res.append(k))
        return self.res[-1]

    def test_portal_callback_matches_client_and_loopback_only(self):
        self.assertEqual(oura.ADDRESS,("127.0.0.1",8879))
        self.assertEqual(oura.CALLBACK,"http://localhost:8879/oura/callback")
        root=Path(__file__).resolve().parents[1]
        for f in ("windows/Halo/Connections.cs","docs/connections.md"):
            self.assertIn(oura.CALLBACK,(root/f).read_text(encoding="utf8"))

    def test_real_loopback_callback_state_and_pkce(self):
        delivered=[]
        with closing(socket.socket()) as scope:
            scope.bind(("127.0.0.1",0))
            endpoint=scope.getsockname()
        self.enterContext(patch.object(oura,"ADDRESS",endpoint))
        self.enterContext(patch.object(oura,"CALLBACK",f"http://localhost:{endpoint[1]}/oura/callback"))
        def navigate(url):
            path=urlsplit(url)
            args=parse_qs(path.query)
            self.assertEqual(path.netloc,"cloud.ouraring.com")
            self.assertEqual(args["scope"],["daily"])
            self.assertEqual(args["code_challenge_method"],["S256"])
            self.assertEqual(args["redirect_uri"],[oura.CALLBACK])
            self.assertNotIn("private-secret",url)
            redirect=urlsplit(args["redirect_uri"][0])
            self.assertEqual(redirect.hostname,"localhost")
            with closing(http.client.HTTPConnection(redirect.hostname,redirect.port,timeout=5)) as client:
                client.request("GET","/oura/callback?state="+args["state"][0]+"&code=fake-returned-code")
                data=client.getresponse()
                delivered.append(data.status)
                self.assertNotIn(b"fake-returned-code",data.read())
        def start(url):
            import threading
            worker=threading.Thread(target=navigate,args=(url,),daemon=True)
            worker.start()
            self.addCleanup(worker.join,4)
        with patch.object(oura.os,"startfile",side_effect=start),patch.object(oura,"request",return_value=
            dict(token_type="Bearer",access_token="test-access",refresh_token="test-refresh",expires_in=7200)) as token:
            auth=oura.connect("client-id","private-secret")
            self.assertEqual(auth["access"],"test-access")
            self.assertEqual(token.call_args.args[0],oura.TOKEN)
            self.assertEqual(token.call_args.kwargs["fields"]["code"],"fake-returned-code")
            self.assertEqual(token.call_args.kwargs["fields"]["redirect_uri"],oura.CALLBACK)
            self.assertGreaterEqual(len(token.call_args.kwargs["fields"]["code_verifier"]),43)
            for i in range(30):
                if delivered:break
                time.sleep(.02)
            self.assertEqual(delivered,[200])

    def test_callback_rejects_different_state_authority_repeated_or_added_scopes(self):
        path="/oura/callback?code=ok&state=match"
        self.assertEqual(oura.callback(path,"localhost:8879","match"),"ok")
        for host in ("127.0.0.1:8879","other","localhost:8880","localhost.example.org:8879"):
            self.assertIsNone(oura.callback(path,host,"match"))
        self.assertIsNone(oura.callback(path,"localhost:8879","wrong"))
        for extra in ("&code=other","&state=other","&scope=daily+email","&error=denied"):
            self.assertFalse(oura.callback(path+extra,"localhost:8879","match"))

    def test_sleep_rotation_pagination_and_minimal_window(self):
        now=datetime.fromisoformat("2026-11-16T09:00:00+08:00")
        account=dict(client="fake",secret="secret",access="old",refresh="previous",expires=0)
        doc=dict(id="sleep-a",bedtime_start=(now-timedelta(hours=9)).isoformat(),
                 bedtime_end=(now-timedelta(hours=1)).isoformat(),type="long_sleep",total_sleep_duration=25500,
                 heart_rate={"items":[123]},hrv=[1,2,3])
        saved=[]
        calls=[dict(token_type="bearer",expires_in=7000,access_token="new",refresh_token="next"),
               dict(data=[doc],next_token="second"),dict(data=[doc])]
        with patch.object(oura,"request",side_effect=calls) as req:
            rows=oura.nights(account,saved.append,now)
            self.assertEqual(saved[0]["refresh"],"next")
            self.assertEqual(req.call_args_list[1].kwargs["access"],"new")
            first=urlsplit(req.call_args_list[1].args[0])
            self.assertEqual(first.path,"/v2/usercollection/sleep")
            self.assertEqual(parse_qs(first.query),{"start_date":["2026-11-10"],"end_date":["2026-11-16T09:00:00+08:00"]})
            self.assertIn("next_token=second",req.call_args_list[2].args[0])
        self.assertEqual(rows,[dict(day="2026-11-16",start="00:00",end="08:00",minutes=425)])

    def test_grants_encrypted_no_plaintext_disconnect_requires_confirmation(self):
        grant=dict(client="test",secret="dummy-private-credential",access="dummy-session",refresh="dummy-refresh")
        with patch.object(oura,"connect",return_value=grant),patch.object(oura,"nights",return_value=[]):
            self.assertTrue(self.act("connect_oura",client="id",secret="hide")["oura"])
        self.assertTrue(self.act("status")["oura"])
        with self.assertRaises(links.LinkError):self.act("forget_oura")
        for text in grant.values():
            if text=="test":continue
            self.assertNotIn(text,json.dumps(self.res))
            for file in self.root.iterdir():self.assertNotIn(text.encode(),file.read_bytes())
        self.assertFalse(self.act("forget_oura",confirmed=True)["oura"])
        self.assertNotIn("oura",self.db.load())

    def test_unknown_inputs_do_not_open_camera_or_oura(self):
        for name in ("preview","connect_camera","connect_oura","sleep","forget_camera","forget_oura"):
            with self.assertRaises(links.LinkError):self.act(name,False)
        for ip in ("127.0.0.1","224.0.0.1","example.org","169.254.42.5","10.0.0.1@host","10.0.0.1:99","10.0.0.255"):
            with self.assertRaises(links.LinkError):links.camera_url(dict(ip=ip,user="user",password="pw"))
        self.assertEqual(links.camera_url(dict(ip="10.0.0.50",user="test",password="demo@/#")),
                         "rtsp://test:demo%40%2F%23@10.0.0.50:554/stream2")

    def test_camera_persists_only_with_first_frame_no_automatic_preview(self):
        fake=dict(ip="10.0.0.52",user="sample",password="synthetic-pass")
        with patch.object(links,"preview",side_effect=links.LinkError("unavailable")):
            with self.assertRaises(links.LinkError):self.act("connect_camera",profile=fake)
            self.assertFalse(self.act("status")["camera"])
        with patch.object(links,"preview",side_effect=lambda config,ready,output:ready()) as live:
            self.assertTrue(self.act("connect_camera",profile=fake)["camera"])
            self.assertTrue(self.act("status")["camera"])
            self.assertEqual(live.call_count,1)
            self.assertNotIn(fake["password"],json.dumps(self.res))
            self.assertFalse(self.act("forget_camera",confirmed=True)["camera"])
            self.assertFalse(self.db.load())
