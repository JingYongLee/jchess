import XCTest

final class JChessFoldUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    private func captureFold(_ name: String) throws {
        Thread.sleep(forTimeInterval: 0.7)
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
        XCTAssertGreaterThan(pngData.count, 4096, "Fold screenshot \(name) unexpectedly tiny")
        let dir = URL(fileURLWithPath: "/tmp/ios_fold_vrt", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try pngData.write(to: dir.appendingPathComponent("\(name).png"))
    }

    func testCaptureFoldFixturesAndOrientation() throws {
        // 1. Portrait Flat
        XCUIDevice.shared.orientation = .portrait
        let app = XCUIApplication()
        app.launchEnvironment["JCHESS_IOS_FOLD_FIXTURE"] = "flat"
        app.launch()
        let win = app.windows.firstMatch
        XCTAssertTrue(win.waitForExistence(timeout: 15.0))
        XCTAssertGreaterThanOrEqual(win.frame.height, 700.0, "Legacy compatibility viewport detected")
        try captureFold("01_ios_flat_portrait")

        // 2. Tabletop Flex (horizontal separating hinge)
        app.terminate()
        app.launchEnvironment["JCHESS_IOS_FOLD_FIXTURE"] = "tabletop"
        app.launch()
        XCTAssertTrue(win.waitForExistence(timeout: 15.0))
        try captureFold("02_ios_tabletop_portrait")

        // 3. Book Posture in Landscape (vertical separating hinge)
        app.terminate()
        XCUIDevice.shared.orientation = .landscapeLeft
        app.launchEnvironment["JCHESS_IOS_FOLD_FIXTURE"] = "book"
        app.launch()
        XCTAssertTrue(win.waitForExistence(timeout: 15.0))
        let dl = Date().addingTimeInterval(4.0)
        while Date() < dl && win.frame.width <= win.frame.height {
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTAssertGreaterThan(win.frame.width, win.frame.height)
        try captureFold("03_ios_book_landscape")

        XCUIDevice.shared.orientation = .portrait
    }
}
