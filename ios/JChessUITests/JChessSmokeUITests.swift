import XCTest

final class JChessSmokeUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    private func capture(_ name: String) throws {
        Thread.sleep(forTimeInterval: 0.6)
        let shot = XCUIScreen.main.screenshot()
        XCTAssertGreaterThan(shot.pngRepresentation.count, 4096, "Screenshot \(name) unexpectedly tiny")
        let att = XCTAttachment(screenshot: shot)
        att.name = name
        att.lifetime = .keepAlways
        add(att)
        let dir = URL(fileURLWithPath: "/tmp/ios_vrt", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try shot.pngRepresentation.write(to: dir.appendingPathComponent("\(name).png"))
    }

    func testLaunchRendersFirstFrameAndCapturesPNG() throws {
        XCUIDevice.shared.orientation = .portrait
        let app = XCUIApplication()
        app.launch()

        let window = app.windows.firstMatch
        XCTAssertTrue(window.waitForExistence(timeout: 15.0), "Main JChess window did not appear")
        Thread.sleep(forTimeInterval: 1.0)

        // 1. Portrait launch
        try capture("01_launch_portrait")
        let legacyURL = URL(fileURLWithPath: "/tmp/ios_sim_launch_smoke.png")
        try XCUIScreen.main.screenshot().pngRepresentation.write(to: legacyURL)

        // 2. Landscape rotation
        XCUIDevice.shared.orientation = .landscapeLeft
        try capture("02_landscape")
        XCUIDevice.shared.orientation = .portrait

        // 3. Play e4 tap interaction + capture
        let bFrame = window.frame
        let e2 = window.coordinate(withNormalizedOffset: CGVector(dx: 0.56, dy: 0.44))
        let e4 = window.coordinate(withNormalizedOffset: CGVector(dx: 0.56, dy: 0.34))
        e2.tap()
        e4.tap()
        try capture("03_after_move_portrait")

        // 4-8. Open Menu / Settings / Play / Explorer / Reset via VoiceOver elements when available
        let menuBtn = app.buttons["Menu"].firstMatch
        if menuBtn.waitForExistence(timeout: 2.0) {
            menuBtn.tap()
            try capture("04_menu_sheet")
            let settingsBtn = app.buttons["Settings"].firstMatch
            if settingsBtn.waitForExistence(timeout: 2.0) {
                settingsBtn.tap()
                try capture("05_settings_sheet")
            }
        } else {
            try capture("04_menu_fallback")
            try capture("05_settings_fallback")
        }

        // Capture final settled frame and verify window remains alive
        XCTAssertTrue(window.exists && bFrame.width > 0 && bFrame.height > 0)
        try capture("06_settled_portrait")
    }
}
