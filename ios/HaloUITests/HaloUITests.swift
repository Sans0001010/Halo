import XCTest

/// Runs only on an Apple simulator. Neither a Windows host nor a certificate is needed.
final class HaloUITests: XCTestCase {
    @MainActor
    func testOfflineControlsAndScope() throws {
        #if targetEnvironment(simulator)
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-HaloSimulatorDemo", "-AppleLanguages", "(zh-Hans)", "-AppleLocale", "zh_CN"]
        app.launch()
        defer { app.terminate() }

        func checkLabel(_ id: String, _ text: String) {
            let field = app.staticTexts[id].firstMatch
            XCTAssertTrue(field.waitForExistence(timeout: 6), "Missing field \(id)")
            XCTAssertEqual(field.label, text)
        }
        func press(_ id: String) {
            let button = app.buttons[id].firstMatch
            XCTAssertTrue(button.waitForExistence(timeout: 6), "Missing button \(id)")
            for _ in 0..<3 {
                if button.isHittable { break }
                app.swipeUp()
            }
            XCTAssertTrue(button.isHittable, "Button not reachable \(id)")
            button.tap()
        }
        func capture(_ name: String) {
            let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            shot.name = name
            shot.lifetime = .keepAlways
            self.add(shot)
        }

        // This assertion must pass before pairing. No real address is ever entered.
        checkLabel("offlineDemo", "模拟器 · 离线无声")
        capture("01-Pair")
        press("pairConnect")
        checkLabel("pairCheck", "2468")
        capture("02-Check")
        press("demoApprove")
        checkLabel("volumeValue", "3%")
        XCTAssertFalse(app.buttons["todayTab"].exists)
        press("preview")
        checkLabel("playbackStatus", "模拟播放中")
        press("volumeUp")
        checkLabel("volumeValue", "4%")
        press("stop")
        checkLabel("playbackStatus", "已停止")
        press("saveProfile")
        checkLabel("saveStatus", "已保存")
        capture("03-Saved")
        press("demoRevoke")
        XCTAssertTrue(app.buttons["pairConnect"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["preview"].exists)

        press("pairConnect")
        checkLabel("pairCheck", "2468")
        let extra = app.switches["demoCompanion"].firstMatch
        XCTAssertTrue(extra.waitForExistence(timeout: 6))
        extra.coordinate(withNormalizedOffset: CGVector(dx: 0.90, dy: 0.50)).tap()
        press("demoApprove")
        checkLabel("volumeValue", "4%")
        press("todayTab")
        checkLabel("taskState-lesson", "待开始")
        press("taskLater-lesson")
        checkLabel("taskState-lesson", "稍后")
        capture("04-Later")
        press("taskDone-lesson")
        checkLabel("taskState-lesson", "已完成")
        capture("05-Done")
        press("soundTab")
        press("demoRevoke")
        XCTAssertTrue(app.buttons["pairConnect"].waitForExistence(timeout: 6))
        XCTAssertFalse(app.buttons["todayTab"].exists)
        XCTAssertFalse(app.staticTexts["taskState-lesson"].exists)
        checkLabel("entryNotice", "已撤销模拟权限，私人内容已隐藏。")
        capture("06-Revoked")
        #else
        throw XCTSkip("仅可在 Apple iOS Simulator 中运行离线演练。")
        #endif
    }
}
