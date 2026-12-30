import XCTest

final class JChessSmokeUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    func testLaunchRendersFirstFrameAndCapturesPNG() throws {
        let app = XCUIApplication()
        app.launch()

        let window = app.windows.firstMatch
        XCTAssertTrue(window.waitForExistence(timeout: 15.0), "Main JChess window did not appear")

        // Allow Metal + piece/icon atlas upload to settle on the initial frame
        Thread.sleep(forTimeInterval: 1.5)

        let shot = XCUIScreen.main.screenshot()
        XCTAssertGreaterThan(shot.pngRepresentation.count, 4096, "Rendered PNG screenshot unexpectedly tiny")

        let attachment = XCTAttachment(screenshot: shot)
        attachment.name = "ios_sim_launch_smoke"
        attachment.lifetime = .keepAlways
        add(attachment)

        // Also persist directly into /tmp for CI artifact upload
        let outURL = URL(fileURLWithPath: "/tmp/ios_sim_launch_smoke.png")
        try shot.pngRepresentation.write(to: outURL)
    }
}
