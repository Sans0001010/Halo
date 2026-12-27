"""Isolated browser component harness. No running Halo server, remote page or real profile."""
from pathlib import Path
import tempfile
import unittest

from platform_halo import Platform

try:
    from playwright.sync_api import sync_playwright, expect, Error
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright not available")
class PlatformWeb(unittest.TestCase):
    def test_local_desktop_component(self):
        temp = tempfile.TemporaryDirectory(prefix="halo-m6-web-")
        self.addCleanup(temp.cleanup)
        model = Platform(Path(temp.name))
        engine = sync_playwright().start()
        self.addCleanup(engine.stop)
        for channel in ("chrome", "msedge", None):
            try:
                browser = engine.chromium.launch(channel=channel, headless=True,
                                                 args=["--disable-background-networking"])
                break
            except Error as e:
                if not any(s in str(e).lower() for s in ("doesn't exist", "not installed", "not found")):
                    raise
        else:
            self.skipTest("Chrome, Edge or Chromium required")
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1180, "height": 850})
        page.set_default_timeout(4000)
        page.route("**/*", lambda route: route.abort())
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_content('<main id="test"></main>')
        root = Path(__file__).resolve().parents[1] / "web"
        page.add_style_tag(path=root / "platform.css")
        page.add_script_tag(path=root / "platform.js")

        def run(name, data):
            result = model.act(name, data, "desktop")
            return [result, model.view("desktop")]

        page.expose_function("submitExercise", run)
        page.evaluate("""v=>{
            const show = s => window.HaloPlatform.render(document.getElementById('test'),s,api)
            const api = {
               page:'platform', notice:()=>{},
               act: async (name,data) => {
                   const [result,state] = await window.submitExercise(name,data)
                   show(state)
                   return result
               }
            }
            show(v)
        }""", model.view("desktop"))
        panel = page.locator('#test')
        bowl = page.locator('[data-plat-plugin="halo.bowl"]')
        button = lambda root, action: root.locator('[data-plat-action="'+action+'"]')
        tab = lambda key: page.locator('[data-plat-tab="'+key+'"]').click()

        def narrow():
            page.set_viewport_size({"width": 320, "height": 780})
            self.assertTrue(page.evaluate("document.body.scrollWidth <= window.innerWidth"))
            page.set_viewport_size({"width": 1180, "height": 850})

        narrow()
        button(bowl, "install").click()
        button(bowl, "enable").click()
        button(bowl, "test").click()
        expect(bowl.locator("output")).to_contain_text("余量偏少")
        narrow()
        button(panel, "skill").click()
        expect(panel.locator(".plat-trace").first).to_contain_text("模拟卡片")
        tab("budget")
        narrow()
        button(panel, "example").click()
        expect(panel.locator('[name="remaining"]')).to_have_value("68")
        button(panel, "reserve").click()
        button(panel, "settle").click()
        expect(panel).to_contain_text("开发已用 1%")
        tab("safety")
        narrow()
        button(panel, "guard").click()
        expect(panel).to_contain_text("18 次非机主")
        tab("releases")
        narrow()
        button(panel, "check").click()
        button(panel, "reject").click()
        expect(panel).to_contain_text("已拒绝切换")
        button(panel, "check").click()
        button(panel, "approve").click()
        expect(panel).to_contain_text("模拟运行 v1.0.1")
        panel.locator('[name="candidate"]').select_option("broken")
        button(panel, "check").click()
        button(panel, "approve").click()
        expect(panel).to_contain_text("自动回退")
        expect(panel).to_contain_text("模拟运行 v1.0.1")
        narrow()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
