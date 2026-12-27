"""In-memory Chrome exercise. No service, LAN access, account or tab with personal data."""
import tempfile
import unittest
from pathlib import Path

from senses import Senses

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sync_playwright, "Requires local Playwright")
class ObservationBrowser(unittest.TestCase):
    def test_offline_scene_and_sensor_panels(self):
        with tempfile.TemporaryDirectory(prefix="halo-observation-chrome-") as folder, sync_playwright() as pw:
            model = Senses(Path(folder))
            for channel in ("chrome", "msedge", None):
                try:
                    browser = pw.chromium.launch(channel=channel, headless=True, args=["--disable-background-networking"])
                    break
                except Error as exc:
                    if not any(t in str(exc).lower() for t in ("install", "not found", "doesn't exist")):
                        raise
            else:
                self.skipTest("Installed Chromium not found")
            try:
                page = browser.new_page(viewport={"width": 1160, "height": 950}, has_touch=True)
                page.route("**/*", lambda route: route.abort())
                page.set_default_timeout(3000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_content("""<html lang="zh"><style>body{font-family:Segoe UI,Microsoft YaHei,sans-serif;
                    margin:18px;background:#f8f8f6}</style><div id="lab"></div></html>""")
                page.add_style_tag(path=ROOT / "web/senses.css")
                page.add_script_tag(path=ROOT / "web/senses.js")
                page.expose_function("snapshot", lambda: model.view("desktop"))
                page.expose_function("applyFixture", lambda a, d: model.act(a, d, "desktop"))
                page.evaluate("""async () => {
                    const root = document.getElementById('lab')
                    const api = {page:'scenes', notice:()=>{}, act:async (action, data) => {
                        const answer = await applyFixture(action,data)
                        await panel(api.page)
                        return answer
                    }}
                    window.panel = async page => {
                        api.page = page
                        HaloSenses.render(root, await snapshot(), api)
                    }
                    await panel('scenes')
                }""")

                def press(key):
                    page.locator(f'[data-sense-do="{key}"]').click()

                def overflow():
                    for width in [1160, 760, 390, 320]:
                        page.set_viewport_size({"width": width, "height": 825})
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width)
                    page.set_viewport_size({"width":1160,"height":950})

                press("signal:activity")
                expect(page.locator(".sense-content h2")).to_have_text("可能已醒")
                press("signal:interaction")
                expect(page.locator(".sense-content h2")).to_have_text("已记录一次")
                page.locator('[data-sense-fold="clock"] summary').click()
                page.locator('[name=start]').fill("04:30")
                page.evaluate("panel('scenes')")
                expect(page.locator('[name=start]')).to_have_value("04:30")
                press("signal:weather")
                expect(page.locator('.sense-facts')).to_contain_text('示例城市')
                expect(page.locator('[name=start]')).to_have_value("04:30")
                overflow()
                page.evaluate("panel('home')")
                for n in range(3):
                    press("sample:B:low")
                    expect(page.locator('[data-sense-channel="B"]')).to_contain_text(f"连续低量 {n+1} / 3")
                expect(page.locator('[data-sense-channel="B"]')).to_contain_text("请检查猫粮")
                page.locator('[data-sense-fold="zoneA"] summary').click()
                page.locator('[data-sense-fold="faultsB"] summary').click()
                form = page.locator('[data-sense-form="zone:A"]')
                form.locator('[name=r0]').fill('20')
                press('sample:B:offline')
                expect(page.locator('[data-sense-channel="B"]')).to_contain_text("离线")
                expect(form.locator('[name=r0]')).to_have_value('20')
                form.locator('button[type=submit]').click()
                expect(page.locator('[data-sense-channel="A"]')).to_contain_text("请校准")
                self.assertEqual(model.view('desktop')['cameras']['A']['room_area'][0], 20)
                form.locator('[name=r0]').fill('23')
                press('preset:A')
                expect(form.locator('[name=r0]')).to_have_value('18')
                overflow()
                press("privacy")
                expect(page.locator(".sense-pair")).to_have_count(0)
                expect(page.locator('[data-sense-do="privacy"]')).to_have_text("退出隐私模式")
                press("privacy")
                expect(page.locator(".sense-pair")).to_have_count(1)
                self.assertFalse(errors)
            finally:
                browser.close()
