import SwiftUI

/// Thin SwiftUI shell hosting the CAMetalLayer-backed `JChessSurfaceViewController`
/// (`libjchess_ios.a` + `libblood_metal_ios.a`).
@main
struct JChessApp: App {
    /// Hosted XCTest unit-test launches set `XCTestConfigurationFilePath` in the app process;
    /// skip booting the live surface & process-global Patricia supervisor so unit tests own it
    /// exclusively (UI tests run in a separate runner process without this env var).
    static var isRunningUnderXCTest: Bool {
        ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil
    }

    var body: some Scene {
        WindowGroup {
            if Self.isRunningUnderXCTest {
                Color.clear
            } else {
                JChessSurfaceContainer()
                    .ignoresSafeArea()
            }
        }
    }
}

struct JChessSurfaceContainer: UIViewControllerRepresentable {
    final class Coordinator {
        let services = SystemServices()
        var assetsPath: String = "assets"
        weak var controller: JChessSurfaceViewController?
        private var vrtPresetApplied: Bool = false

        @discardableResult
        func pumpInbound(handle: UInt64) -> Bool {
            var transferred = 0
            #if DEBUG
            if !vrtPresetApplied {
                vrtPresetApplied = true
                if ProcessInfo.processInfo.environment["JCHESS_AUTOMATION"] == "1" {
                    if BloodFFI.pushInbound(handle: handle, payload: "AUTOMATION|1") {
                        transferred += 1
                    }
                }
                if let preset = ProcessInfo.processInfo.environment["JCHESS_VRT_STATE"], !preset.isEmpty {
                    if BloodFFI.pushInbound(handle: handle, payload: "AUTOMATION|1") {
                        transferred += 1
                    }
                    if BloodFFI.pushInbound(handle: handle, payload: "VRT_PRESET|0|\(preset)") {
                        transferred += 1
                    }
                }
            }
            #endif
            transferred += services.inboundRing.drainWithBackpressure(maxBatch: 128) { msg in
                BloodFFI.pushInbound(handle: handle, payload: msg)
            }
            return transferred > 0 || services.inboundRing.hasPendingItems
        }

        func flushOutboundEffects(handle: UInt64) {
            // Drain all queued outbound effects without truncating a trailing lifecycle stop
            // even when an extended burst of engine commands precedes suspension.
            while true {
                let batch = BloodFFI.drainOutboundEffects(handle: handle)
                if batch.isEmpty {
                    break
                }
                for eff in batch {
                    services.dispatch(effectLine: eff, assetsDir: assetsPath, presenter: controller)
                }
                if batch.count < 64 {
                    break
                }
            }
        }

        @discardableResult
        func pump(handle: UInt64) -> Bool {
            flushOutboundEffects(handle: handle)
            let transferred = services.inboundRing.drainWithBackpressure(maxBatch: 128) { msg in
                BloodFFI.pushInbound(handle: handle, payload: msg)
            }
            return transferred > 0 || services.inboundRing.hasPendingItems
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
        vc.onPumpInbound = { handle in
            coord.pumpInbound(handle: handle)
        }
        vc.onPumpEffects = { handle in
            coord.pump(handle: handle)
        }
        vc.onFlushOutboundEffects = { handle in
            coord.flushOutboundEffects(handle: handle)
        }
        return vc
    }

    func updateUIViewController(_ uiViewController: JChessSurfaceViewController, context: Context) {}
}
