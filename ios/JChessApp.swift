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
    final class Coordinator {
        let services = SystemServices()
        var assetsPath: String = "assets"
        weak var controller: JChessSurfaceViewController?
        private var vrtPresetApplied: Bool = false

        func pump(handle: UInt64) {
            #if DEBUG
            if !vrtPresetApplied {
                vrtPresetApplied = true
                if ProcessInfo.processInfo.environment["JCHESS_AUTOMATION"] == "1" {
                    BloodFFI.pushInbound(handle: handle, payload: "AUTOMATION|1")
                }
                if let preset = ProcessInfo.processInfo.environment["JCHESS_VRT_STATE"], !preset.isEmpty {
                    BloodFFI.pushInbound(handle: handle, payload: "AUTOMATION|1")
                    BloodFFI.pushInbound(handle: handle, payload: "VRT_PRESET|0|\(preset)")
                }
            }
            #endif
            services.inboundRing.drainWithBackpressure(maxBatch: 128) { msg in
                BloodFFI.pushInbound(handle: handle, payload: msg)
            }
            for eff in BloodFFI.drainOutboundEffects(handle: handle) {
                services.dispatch(effectLine: eff, assetsDir: assetsPath, presenter: controller)
            }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIViewController(context: Context) -> JChessSurfaceViewController {
        let fm = FileManager.default
        let docs = fm.urls(for: .documentDirectory, in: .userDomainMask).first
            ?? fm.temporaryDirectory
        let snapshotURL = docs.appendingPathComponent("jchess_state.bin")
        let dbURL = docs.appendingPathComponent("jchess.db")
        let assetsURL = Bundle.main.resourceURL?.appendingPathComponent("assets")
            ?? docs.appendingPathComponent("assets")
        let openingsURL = assetsURL.appendingPathComponent("openings/names.tsv")
        let vc = JChessSurfaceViewController(
            snapshotURL: snapshotURL,
            dbURL: dbURL,
            openingsURL: fm.fileExists(atPath: openingsURL.path) ? openingsURL : nil,
            assetsURL: assetsURL
        )
        let coord = context.coordinator
        coord.assetsPath = assetsURL.path
        coord.controller = vc
        coord.services.inboundRing.onWake = { [weak vc] in
            vc?.wakeDisplayLink()
        }
        vc.onPumpEffects = { handle in
            coord.pump(handle: handle)
        }
        return vc
    }

    func updateUIViewController(_ uiViewController: JChessSurfaceViewController, context: Context) {}
}
