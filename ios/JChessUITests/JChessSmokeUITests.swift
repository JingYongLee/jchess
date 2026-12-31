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

    private func squareElement(_ app: XCUIApplication, _ sq: String) -> XCUIElement {
        let pred = NSPredicate(format: "label == %@", sq)
        let btn = app.buttons.matching(pred).firstMatch
        if btn.exists { return btn }
        return app.otherElements.matching(pred).firstMatch
    }

    func testLaunchRendersFirstFrameAndCapturesPNG() throws {
        XCUIDevice.shared.orientation = .portrait
        let app = XCUIApplication()
        app.launchEnvironment["JCHESS_AUTOMATION"] = "1"
        app.launch()

        let window = app.windows.firstMatch
        XCTAssertTrue(window.waitForExistence(timeout: 15.0), "Main JChess window did not appear")
        Thread.sleep(forTimeInterval: 1.0)

        // Guard against legacy 320x480 compatibility letterboxing (requires UILaunchScreen in Info.plist)
        // 600pt admits iPhone SE 2/3 (667pt) while still catching 480pt legacy letterboxing.
        XCTAssertGreaterThanOrEqual(
            window.frame.height,
            600.0,
            "iOS window appears letterboxed in legacy compatibility mode (frame=\(window.frame))"
        )
        XCTAssertGreaterThanOrEqual(
            window.frame.width,
            370.0,
            "iOS portrait window unexpectedly narrow (frame=\(window.frame))"
        )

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

        // 3. Play e4 via real accessible board square elements (e2 -> e4)
        let e2Sq = squareElement(app, "e2")
        let e4Sq = squareElement(app, "e4")
        XCTAssertTrue(e2Sq.waitForExistence(timeout: 5.0), "Accessible board square 'e2' not found")
        XCTAssertTrue(e4Sq.waitForExistence(timeout: 5.0), "Accessible board square 'e4' not found")
        e2Sq.tap()
        Thread.sleep(forTimeInterval: 0.25)
        e4Sq.tap()
        Thread.sleep(forTimeInterval: 0.5)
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
        XCTAssertTrue(window.exists && window.frame.width > 0 && window.frame.height > 0)
        try capture("06_settled_portrait")
    }
}
