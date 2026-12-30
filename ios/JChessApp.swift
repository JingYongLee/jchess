import SwiftUI
import MetalKit

/// Thin SwiftUI / MetalKit host for `libjchess_ios.a` (built via `./scripts/build_ios_staticlib.sh`).
@main
struct JChessApp: App {
    var body: some Scene {
        WindowGroup {
            JChessMetalView()
                .ignoresSafeArea()
        }
    }
}

struct JChessMetalView: UIViewRepresentable {
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> MTKView {
        let view = MTKView()
        view.device = MTLCreateSystemDefaultDevice()
        view.colorPixelFormat = .bgra8Unorm_srgb
        view.preferredFramesPerSecond = 60
        view.delegate = context.coordinator
        context.coordinator.openIfNeeded()
        return view
    }

    func updateUIView(_ uiView: MTKView, context: Context) {}

    final class Coordinator: NSObject, MTKViewDelegate {
        private var handle: UInt64 = 0
        private var imeBottomPt: CGFloat = 0
        private weak var mtkViewRef: MTKView?
        private var kbObservers: [NSObjectProtocol] = []

        private func checkBloodTrap(_ op: String) {
            let code = blood_last_trap_code()
            if code != 0 {
                let msg = blood_last_trap_msg().map { String(cString: $0) } ?? ""
                NSLog("jchess iOS FFI trap in %@: code=%u msg=%@", op, code, msg)
            }
        }

        func openIfNeeded() {
            guard handle == 0 else { return }
            handle = jchess_ios_open(nil, 0)
            checkBloodTrap("jchess_ios_open")
            guard handle != 0 else { return }
            let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first
            let dbPath = docs?.appendingPathComponent("jchess.db").path ?? "jchess.db"
            let openingsPath = Bundle.main.path(forResource: "names", ofType: "tsv", inDirectory: "openings") ?? ""
            dbPath.utf8CString.withUnsafeBufferPointer { dbBuf in
                openingsPath.utf8CString.withUnsafeBufferPointer { opBuf in
                    _ = jchess_ios_configure_paths(
                        handle,
                        UnsafePointer(OpaquePointer(dbBuf.baseAddress)),
                        max(0, dbBuf.count - 1),
                        UnsafePointer(OpaquePointer(opBuf.baseAddress)),
                        max(0, opBuf.count - 1)
                    )
                    checkBloodTrap("jchess_ios_configure_paths")
                }
            }
            let nc = NotificationCenter.default
            kbObservers.append(
                nc.addObserver(forName: UIResponder.keyboardWillChangeFrameNotification, object: nil, queue: .main) { [weak self] note in
                    guard let self, let rect = (note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? NSValue)?.cgRectValue else { return }
                    let screenH = UIScreen.main.bounds.height
                    self.imeBottomPt = max(0, screenH - rect.origin.y)
                    self.pushInsets()
                }
            )
            kbObservers.append(
                nc.addObserver(forName: UIResponder.keyboardWillHideNotification, object: nil, queue: .main) { [weak self] _ in
                    self?.imeBottomPt = 0
                    self?.pushInsets()
                }
            )
        }

        private func pushInsets() {
            guard handle != 0, let view = mtkViewRef else { return }
            let ins = view.safeAreaInsets
            _ = jchess_ios_set_insets(
                handle,
                Float(ins.top),
                Float(ins.bottom),
                Float(ins.left),
                Float(ins.right),
                Float(imeBottomPt)
            )
            checkBloodTrap("jchess_ios_set_insets")
        }

        func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {
            mtkViewRef = view
            guard handle != 0 else { return }
            pushInsets()
            let scale = max(view.contentScaleFactor, 1.0)
            let w16 = Int32((size.width / scale) * 16.0)
            let h16 = Int32((size.height / scale) * 16.0)
            _ = jchess_ios_event(handle, 2, 0, w16, h16, DispatchTime.now().uptimeNanoseconds, UIAccessibility.isReduceMotionEnabled)
            checkBloodTrap("jchess_ios_event(resize)")
        }

        func draw(in view: MTKView) {
            mtkViewRef = view
            guard handle != 0 else { return }
            _ = jchess_ios_event(handle, 1, 0, 0, 0, DispatchTime.now().uptimeNanoseconds, UIAccessibility.isReduceMotionEnabled)
            checkBloodTrap("jchess_ios_event(frame)")
        }

        deinit {
            for obs in kbObservers {
                NotificationCenter.default.removeObserver(obs)
            }
            if handle != 0 {
                _ = jchess_ios_close(handle)
                checkBloodTrap("jchess_ios_close")
                handle = 0
            }
        }
    }
}
