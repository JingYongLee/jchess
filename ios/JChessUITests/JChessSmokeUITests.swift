import XCTest

final class JChessSmokeUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    private func capture(_ name: String) throws {
        Thread.sleep(forTimeInterval: 0.6)
        let shot = XCUIScreen.main.screenshot()
        let img = shot.image
        let pngData: Data
        if img.imageOrientation != .up {
            let fmt = UIGraphicsImageRendererFormat()
            fmt.scale = img.scale
            fmt.opaque = true
            let rendered = UIGraphicsImageRenderer(size: img.size, format: fmt).image { _ in
                img.draw(in: CGRect(origin: .zero, size: img.size))
            }
            pngData = rendered.pngData() ?? shot.pngRepresentation
        } else {
            pngData = shot.pngRepresentation
        }
        XCTAssertGreaterThan(pngData.count, 4096, "Screenshot \(name) unexpectedly tiny")
        let att = XCTAttachment(data: pngData, uniformTypeIdentifier: "public.png")
        att.name = name
        att.lifetime = .keepAlways
        add(att)
        let dir = URL(fileURLWithPath: "/tmp/ios_vrt", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try pngData.write(to: dir.appendingPathComponent("\(name).png"))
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

        // 2. Landscape rotation (wait for real landscape dimensions)
        XCUIDevice.shared.orientation = .landscapeLeft
        let deadline = Date().addingTimeInterval(4.0)
        while Date() < deadline && window.frame.width <= window.frame.height {
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTAssertGreaterThan(
            window.frame.width,
            window.frame.height,
            "Window did not rotate into landscape (frame=\(window.frame))"
        )
        try capture("02_landscape")
        XCUIDevice.shared.orientation = .portrait
        let portDeadline = Date().addingTimeInterval(4.0)
        while Date() < portDeadline && window.frame.height <= window.frame.width {
            Thread.sleep(forTimeInterval: 0.2)
        }

        // 3. Play e4 tap interaction + capture
        let bFrame = window.frame
        let e2 = window.coordinate(withNormalizedOffset: CGVector(dx: 0.56, dy: 0.44))
        let e4 = window.coordinate(withNormalizedOffset: CGVector(dx: 0.56, dy: 0.34))
        e2.tap()
        e4.tap()
        try capture("03_after_move_portrait")

        // 4-5. Open Menu -> Settings via real VoiceOver accessibility elements (fail loudly if missing)
        let menuBtn = app.buttons["Menu"].firstMatch
        XCTAssertTrue(menuBtn.waitForExistence(timeout: 5.0), "VoiceOver 'Menu' button did not appear")
        menuBtn.tap()
        try capture("04_menu_sheet")

        let settingsBtn = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "Settings")).firstMatch
        XCTAssertTrue(settingsBtn.waitForExistence(timeout: 5.0), "VoiceOver 'Settings' button did not appear in Menu sheet")
        settingsBtn.tap()
        try capture("05_settings_sheet")

        // Capture final settled frame and verify window remains alive
        XCTAssertTrue(window.exists && bFrame.width > 0 && bFrame.height > 0)
        try capture("06_settled_portrait")
    }
}
