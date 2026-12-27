"""Render the life panels with a temporary encrypted store and a fresh offline browser context."""
from pathlib import Path
import os
import tempfile
import unittest

from life import Life

try:
    from playwright.sync_api import sync_playwright, expect, Error
except ImportError:
    sync_playwright = None


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sync_playwright, "Chrome or Edge and Playwright required")
class LifeInterface(unittest.TestCase):
    def test_desktop_and_phone(self):
        folder = tempfile.TemporaryDirectory(prefix="halo-interface-")
        self.addCleanup(folder.cleanup)
        service = Life(Path(folder.name), demo=True)
        engine = sync_playwright().start()
        self.addCleanup(engine.stop)
        for channel in ["chrome", "msedge", None]:
            try:
                browser = engine.chromium.launch(channel=channel, headless=True,
                                                  args=["--disable-background-networking"])
                break
            except Error as exc:
                if not any(x in str(exc).lower() for x in ("doesn't exist", "not found", "not installed")):
                    raise
        else:
            self.skipTest("No installed Chromium")
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1200, "height": 850})
        page.set_default_timeout(4000)
        page.route("**/*", lambda route: route.abort())
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_content("""<html lang="zh"><style>
            body{font:15px 'Microsoft Yahei',sans-serif;margin:0;background:#f6f7f5}
            main{padding:16px;margin:auto;max-width:1050px}</style><main id="root"></main></html>""")
        page.add_style_tag(path=ROOT / "web/life.css")
        page.add_script_tag(path=ROOT / "web/life.js")
        page.expose_function("dispatch", lambda role,a,b: service.act(a,b,role))
        page.expose_function("state", service.view)
        page.evaluate("""() => {
            const root = document.querySelector('#root')
            window.show = async (page,role='desktop') => {
              const api={page,role,stop:()=>{},notice:()=>{},go:name=>show(name,role),
                act:async (a,b)=>{const res=await dispatch(role,a,b);await show(page,role);return res}}
              HaloLife.render(root,await state(role),api)
            }
          }""")
        images = Path(tempfile.mkdtemp(prefix="halo-life-images-")) if os.getenv("HALO_LIFE_IMAGES") else None
        if images:
            print("UI fixtures", images)
        loc = page.locator
        for tab in ("today","life","memory"):
            page.evaluate("(tab)=>show(tab)", tab)
            for width in [1200,768,375,320]:
                page.set_viewport_size({"width":width,"height":850})
                self.assertTrue(page.evaluate("document.body.scrollWidth<=innerWidth"),(width,tab))
                if images and width in (1200,375):
                    page.screenshot(path=images / f"{tab}-{width}.png", full_page=True)
        page.set_viewport_size({"width":375,"height":812})
        page.evaluate("show('today','companion')")
        loc(".life-chat input[name=text]").fill("今天第一件事是什么")
        page.evaluate("show('today','companion')")
        expect(loc(".life-chat input[name=text]")).to_have_value("今天第一件事是什么")
        loc(".life-compose button").click()
        expect(loc(".life-answer")).to_contain_text("交项目")
        loc('[data-life=later]').first.click()
        expect(loc(".life-task").first).to_contain_text("提醒")
        loc('[data-life=done]').first.click()
        expect(loc(".life-count")).to_contain_text("1 项待办")
        page.evaluate("show('today')")
        expect(loc(".life-count")).to_contain_text("1 项待办")
        page.evaluate("show('life')")
        loc('[data-module=money]').click()
        loc('textarea[name=text]').fill("32.50 午餐")
        loc(".life-form [type=submit]").click()
        expect(loc(".life-summary")).to_contain_text("32.50")
        loc('[data-life=pause]').click()
        expect(loc(".life-record")).to_contain_text("已暂停")
        loc('[data-life=pause]').click()
        expect(loc(".life-summary")).to_contain_text("32.50")
        loc('[data-life=memory]').click()
        loc('input[name=q]').fill("午餐")
        expect(loc(".life-results .life-entry")).to_have_count(1)
        loc('[data-life=correct]').click()
        loc('dialog textarea').fill("54.30 午餐")
        loc('dialog .life-solid').click()
        expect(loc(".life-entry")).to_contain_text("54.30")
        loc('[data-life=reset]').click()
        loc('[data-life=preview]').last.click()
        loc('dialog textarea').fill("遗忘演练样本")
        loc('dialog .life-solid').click()
        expect(loc(".life-results .life-entry")).to_have_count(1)
        self.assertFalse(errors)
