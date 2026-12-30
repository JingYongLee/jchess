import SwiftUI

/// Thin SwiftUI shell hosting the CAMetalLayer-backed `JChessSurfaceViewController`
/// (`libjchess_ios.a` + `libblood_metal_ios.a`).
@main
struct JChessApp: App {
    var body: some Scene {
        WindowGroup {
            JChessSurfaceContainer()
                .ignoresSafeArea()
        }
    }
}

struct JChessSurfaceContainer: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> JChessSurfaceViewController {
        let fm = FileManager.default
        let docs = fm.urls(for: .documentDirectory, in: .userDomainMask).first
            ?? fm.temporaryDirectory
        let snapshotURL = docs.appendingPathComponent("jchess_state.bin")
        let dbURL = docs.appendingPathComponent("jchess.db")
        let assetsURL = Bundle.main.resourceURL?.appendingPathComponent("assets")
            ?? docs.appendingPathComponent("assets")
        let openingsURL = assetsURL.appendingPathComponent("openings/names.tsv")
        return JChessSurfaceViewController(
            snapshotURL: snapshotURL,
            dbURL: dbURL,
            openingsURL: fm.fileExists(atPath: openingsURL.path) ? openingsURL : nil,
            assetsURL: assetsURL
        )
    }

    func updateUIViewController(_ uiViewController: JChessSurfaceViewController, context: Context) {}
}
