"""A01 and morning flow in real Chromium. The phone, sound and wake events are simulated.

Run from Halo with python -m unittest discover -s tests -p test_web.py -v.
Set MORNING_TEST_SCREENSHOTS=1 for sanitized PNGs in a new temporary directory.
"""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

from host import Host, Server
from playback import DemoAudio
from voice import EN_PREVIEW

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sys.platform == "win32" and sync_playwright, "Needs Windows and Playwright")
class RemoteTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="morning-browser-data-")
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.images = None
        if os.environ.get("MORNING_TEST_SCREENSHOTS") == "1":
            self.images = Path(tempfile.mkdtemp(prefix="morning-browser-images-"))
            print("Demo screenshots:", self.images)

        engine = sync_playwright().start()
        self.addCleanup(engine.stop)
        for channel in ("chrome", "msedge", None):
            try:
                browser = engine.chromium.launch(channel=channel, headless=True,
                                                 args=["--disable-background-networking"])
                break
            except Error as exc:
                if not any(hint in str(exc).lower() for hint in ("doesn't exist", "not found", "not installed")):
                    raise
        else:
            self.skipTest("No installed Chrome, Edge or Chromium available.")
        self.addCleanup(browser.close)
        self.server = Server(port=0)
        self.host = self.create_host()
        self.server.start(self.host)
        self.addCleanup(self.server.end)
        self.addCleanup(lambda: self.host.revoke())
        self.desktop = browser.new_page(viewport={"width": 1366, "height": 900})
        self.phone = browser.new_page(viewport={"width": 375, "height": 812}, is_mobile=True,
                                      has_touch=True, color_scheme="dark", reduced_motion="reduce")
        self.errors = []
        for page in (self.desktop, self.phone):
            page.set_default_timeout(6000)
            page.on("pageerror", lambda e: self.errors.append(str(e)))
            page.route("**/*", self.only_local)

    def create_host(self):
        voice = SimpleNamespace(name="英文模拟样音", phrase=EN_PREVIEW, clips={})
        return Host(self.data, self.server.origin, demo=True, voice=voice,
                    adapter=DemoAudio(), active=lambda: True)

    def only_local(self, route):
        if route.request.url.startswith(self.server.origin + "/"):
            route.continue_()
        else:
            self.errors.append("Unexpected non-local request")
            route.abort()

    def capture(self, page, filename):
        if self.images:
            expect(page.locator("#notice")).to_be_empty(timeout=8000)
            page.screenshot(path=self.images / filename, full_page=True)

    def open_desktop(self):
        self.desktop.goto("about:blank")
        self.desktop.goto(self.server.origin + "/#token=" + self.host.desktop)
        expect(self.desktop.locator(".connection")).to_have_text("本机在线")
        self.desktop.locator('#sideNav a[href="#listen"]').click()
        self.assertFalse("#token=" in self.desktop.url)

    def test_simulated_phone_and_desktop(self):
        d, f = self.desktop.locator, self.phone.locator
        self.open_desktop()
        expect(d("#preview")).to_be_disabled()
        d("#choose").click()
        expect(d("#preview")).to_be_enabled()
        d("#delay").select_option("5")
        d("#preview").click()
        expect(d("#receipt")).to_contain_text("已排队")
        d("#listen .stop").click()
        expect(d("#receipt")).to_contain_text("已停止")
        d("#delay").select_option("0")

        d("#pairStart").click()
        expect(d("#pin")).to_be_visible()
        self.phone.goto(self.server.origin + "/phone")
        f("#code").fill(d("#pin").inner_text())
        f("#connect").click()
        expect(f("#joinStatus")).to_contain_text("核对号")
        expect(f("#player")).to_be_hidden()
        expect(d("#check")).to_contain_text("核对号")
        self.assertIn(d("#check").inner_text(), f("#joinStatus").inner_text())
        d("#approve").click()
        expect(f("#preview")).to_be_enabled()
        expect(f(".demoLabel")).to_be_visible()
        expect(f("#device")).to_have_count(0)
        expect(f("#events")).to_have_count(0)
        f("#preview").click()
        expect(f("#receipt")).to_contain_text("模拟播放中")
        f("#up").click()
        expect(f("#gainText")).to_have_text("4%")
        expect(d("#gainText")).to_have_text("4%")
        f(".stop").click()
        expect(f("#receipt")).to_contain_text("已停止")
        f("#preview").click()
        expect(f("#receipt")).to_contain_text("模拟播放中")
        expect(f("#preview")).to_be_disabled()
        expect(f("#receipt")).to_contain_text("模拟播放完成", timeout=14000)
        f("#save").click()
        expect(f("#saved")).to_contain_text("已保存")
        expect(d("#makeDefault")).to_be_enabled()
        d("#makeDefault").click()
        expect(d("#makeDefault")).to_contain_text("已设")
        self.capture(self.desktop, "desktop.png")
        self.capture(self.phone, "phone.png")

        d('#sideNav a[href="#demo"]').click()
        d('[data-event="alarm"]').click()
        expect(d("#wakeState")).to_have_text("可能已醒")
        d('[data-event="activity"]').click()
        expect(d("#wakeState")).to_have_text("仅文字")
        self.capture(self.desktop, "morning.png")
        d("#speak").check()
        d("#replay").click()
        expect(d("#wakeState")).to_have_text("等待播报")
        expect(f("#gain")).to_be_disabled()
        d("#demo .stop").click()
        expect(d("#wakeState")).to_have_text("已停止")
        d('#sideNav a[href="#listen"]').click()
        d("#revoke").click()
        expect(f("#offline")).to_contain_text("失效")
        expect(f("#player")).to_be_hidden()

        # A new host instance reads the same isolated DPAPI-protected profile.
        self.host.revoke()
        self.server.host = self.host = self.create_host()
        self.open_desktop()
        expect(d("#gainText")).to_have_text("4%")
        expect(d("#makeDefault")).to_contain_text("已设")
        expect(d("#receipt")).to_have_text("尚未试听")
        self.assertFalse(self.errors)
