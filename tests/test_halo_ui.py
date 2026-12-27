"""Desktop ↔ phone with a loopback demo Host. Fixtures only, no audio or account access."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from host import Host, Server
from playback import DemoAudio

try:
    from playwright.sync_api import sync_playwright, expect, Error
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sys.platform == "win32" and sync_playwright, "Needs Windows and Playwright")
class HaloSharedUI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-companion-ui-")
        self.addCleanup(temp.cleanup)
        self.server = Server(port=0)
        with patch("hub.LocalInput", return_value=SimpleNamespace(available=False)):
            self.host = Host(Path(temp.name), self.server.origin, demo=True, active=lambda: True,
                             voice=SimpleNamespace(name="中文模拟音色", phrase="无声样例", clips={}),
                             adapter=DemoAudio())
        self.server.start(self.host)
        self.addCleanup(self.server.end)
        self.addCleanup(self.host.revoke)

        engine = sync_playwright().start()
        self.addCleanup(engine.stop)
        for channel in ("chrome", "msedge", None):
            try:
                browser = engine.chromium.launch(channel=channel, headless=True,
                                                 args=["--disable-background-networking"])
                break
            except Error as exc:
                if not any(s in str(exc).lower() for s in ("doesn't exist", "not installed", "not found")):
                    raise
        else:
            self.skipTest("Chrome, Edge or Chromium required")
        self.addCleanup(browser.close)
        # Distinct nonpersistent browser contexts. Private browser data is never imported.
        self.desktop = browser.new_page(viewport={"width": 1366, "height": 900})
        self.phone = browser.new_page(viewport={"width": 375, "height": 812}, is_mobile=True,
                                      has_touch=True, reduced_motion="reduce")
        self.errors = []
        for page in (self.desktop, self.phone):
            page.set_default_timeout(7000)
            page.on("pageerror", lambda error: self.errors.append(str(error)))
            page.route("**/*", self.guard_request)
            page.add_init_script("""
                window.__captureRequests = 0;
                if (navigator.mediaDevices) {
                  Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
                    value: () => {
                      window.__captureRequests++;
                      return Promise.reject(new Error("Media capture forbidden in fixture"));
                    }
                  });
                }
            """)

    def guard_request(self, route):
        url = route.request.url
        if url.startswith(self.server.origin + "/") and "/v1/speech/pcm" not in url:
            return route.continue_()
        self.errors.append("Non-local request or raw audio upload attempted")
        route.abort()

    def width_check(self, page, label):
        original = page.viewport_size
        for width in (320, 375, 430):
            page.set_viewport_size({"width": width, "height": 812})
            w = page.evaluate("""() => [document.documentElement.scrollWidth,
                document.body.scrollWidth, window.innerWidth]""")
            self.assertLessEqual(max(w), width, (label, width, w))
        page.set_viewport_size(original)

    def nav(self, name):
        self.desktop.locator('#sideNav a[href="#' + name + '"]').click()

    def pair(self, extra):
        d, p = self.desktop.locator, self.phone.locator
        self.nav("listen")
        d("#pairStart").click()
        expect(d("#pin")).to_be_visible()
        self.phone.goto(self.server.origin + "/phone")
        expect(p("#join")).to_be_visible()
        self.width_check(self.phone, "join")
        p("#code").fill(d("#pin").inner_text())
        p("#connect").click()
        expect(p("#joinStatus")).to_contain_text("核对号")
        expect(d("#check")).to_contain_text("核对号")
        self.assertTrue(d("#check").inner_text() in p("#joinStatus").inner_text())
        expect(p("#personal")).to_be_hidden()
        expect(d("#extra")).not_to_be_checked()
        if extra:
            d("#extra").check()
        d("#approve").click()
        expect(p(".connection")).to_have_text("已配对")
        self.width_check(self.phone, "player")
        if extra:
            expect(p("#companionNav")).to_be_visible()
            p('#companionNav a[href="#today"]').click()
            expect(p(".life-chat")).to_be_visible()
        else:
            expect(p("#companionNav")).to_be_hidden()

    def assert_revoked(self):
        p = self.phone.locator
        expect(p("#offline")).to_contain_text("失效")
        expect(p("#personal")).to_be_hidden()
        expect(p("#companionNav")).to_be_hidden()
        expect(p(".life-chat, .life-tasks, .life-log")).to_have_count(0)
        self.assertFalse(self.phone.evaluate("Boolean(sessionStorage.getItem('halo.remote'))"))
        self.assertNotIn("演练散步", p("body").text_content())
        self.assertNotIn("演练健康", p("body").text_content())

    def test_companion_voice_tasks_guest_and_scope_reset(self):
        d, p = self.desktop.locator, self.phone.locator
        normal, private = "演练散步十分钟", "演练健康记录仅电脑可见"
        self.desktop.goto(self.server.origin + "/#token=" + self.host.desktop)
        expect(d(".connection")).to_have_text("本机在线")
        for title in (normal, private):
            d('.life-add input[name="title"]').fill(title)
            d(".life-add button").click()
            expect(d(".life-task").filter(has_text=title)).to_be_visible()
        row = d(".life-task").filter(has_text=normal)
        row.locator('[data-life="later"]').click()
        expect(row.locator("small")).to_contain_text("稍后")
        self.width_check(self.desktop, "desktop-today")

        self.pair(extra=True)
        shared = p(".life-task").filter(has_text=normal)
        expect(shared.locator("small")).to_contain_text("稍后")
        self.assertNotIn(private, p("body").text_content())
        self.width_check(self.phone, "companion-today")
        p("#speakHere").click()
        dialog = p("dialog.halo-dialog")
        expect(dialog).to_be_visible()
        expect(dialog).to_contain_text("不会打开麦克风")
        expect(dialog.locator("input")).to_have_value("今天第一件事是什么")
        self.width_check(self.phone, "speech-dialog")
        dialog.locator("button.primary").click()
        expect(dialog).to_be_hidden()
        expect(p(".life-answer").last).to_contain_text("交项目")
        shared.locator('.life-job-actions [data-life="done"]').click()
        expect(shared).to_have_count(0)
        self.nav("today")
        expect(d(".life-answer").last).to_contain_text("交项目")
        expect(d(".life-time").last).to_contain_text("手机")
        expect(row).to_have_count(0)
        d(".life-tasks details summary").click()
        expect(d(".life-past").filter(has_text=normal)).to_contain_text("已完成")
        expect(d(".life-task").filter(has_text=private)).to_be_visible()
        self.assertEqual(self.phone.evaluate("window.__captureRequests"), 0)
        self.assertEqual(self.desktop.evaluate("window.__captureRequests"), 0)

        # An open dialog and draft must disappear together with the paired credentials.
        p("#speakHere").click()
        dialog.locator("input").fill("演练散步未提交")
        self.nav("controls")
        d("#guest").click()
        expect(d("#guardReport")).to_contain_text("已隐藏")
        self.assert_revoked()
        expect(dialog).to_be_hidden()
        expect(dialog.locator("input")).to_have_value("")
        self.nav("today")
        expect(d("#todayInfo")).to_contain_text("私人内容已隐藏")
        expect(d(".life-task, .life-log")).to_have_count(0)
        self.assertNotIn(private, d("body").text_content())
        self.nav("controls")
        d("#guest").click()
        expect(d("#guest")).to_have_text("开启访客模式")
        self.assert_revoked()

        # The audio-only grant does not inherit companion access from the previous session.
        self.pair(extra=False)
        self.phone.goto(self.server.origin + "/phone#today")
        expect(p("#player")).to_be_visible()
        expect(p("#personal")).to_be_hidden()
        expect(p("#companionNav")).to_be_hidden()
        expect(p(".life-chat, .life-tasks, .life-log")).to_have_count(0)
        d("#revoke").click()
        self.assert_revoked()
        self.assertEqual(self.errors, [])

    def test_writer_stop_clear_render_and_scope(self):
        if not self.host.writer.available:
            self.skipTest("未放置问答模型")
        page=self.desktop
        page.goto(self.server.origin+"/#token="+self.host.desktop)
        expect(page.locator(".life-chat")).to_be_visible()
        self.nav("writer")
        self.width_check(page,"writer")
        page.locator("#prompt").fill("请给我一句中文的晨间问候。")
        page.locator("#ask").click()
        expect(page.locator("#ask")).to_have_text("停止生成")
        page.locator("#ask").click()
        expect(page.locator("#answer")).to_contain_text("已停止")
        page.locator("#ask").click()
        expect(page.locator("#ask")).to_have_text("停止生成")
        expect(page.locator("#ask")).to_have_text("开始生成",timeout=100000)
        state=self.host.writer.view()
        self.assertTrue(state["answer"] and not state["error"])
        self.assertEqual(page.locator("#answer").inner_text().strip(),state["answer"])
        page.locator("#clearAnswer").click()
        expect(page.locator("#answer")).to_be_hidden()
        expect(page.locator("#prompt")).to_have_value("")
        page.locator("#prompt").fill("临时问题")
        page.locator("#privacyBtn").click()
        expect(page.locator("#prompt")).to_have_count(0)
        self.assertNotIn("临时问题", page.locator("body").text_content())
        self.assertEqual(self.errors,[])
