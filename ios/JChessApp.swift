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

        func openIfNeeded() {
            guard handle == 0 else { return }
            handle = jchess_ios_open(nil, 0)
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
                }
            }
        }

        func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {
            guard handle != 0 else { return }
            let scale = max(view.contentScaleFactor, 1.0)
            let w16 = Int32((size.width / scale) * 16.0)
            let h16 = Int32((size.height / scale) * 16.0)
            _ = jchess_ios_event(handle, 2, 0, w16, h16, DispatchTime.now().uptimeNanoseconds, UIAccessibility.isReduceMotionEnabled)
        }

        func draw(in view: MTKView) {
            guard handle != 0 else { return }
            _ = jchess_ios_event(handle, 1, 0, 0, 0, DispatchTime.now().uptimeNanoseconds, UIAccessibility.isReduceMotionEnabled)
        }

        deinit {
            if handle != 0 {
                _ = jchess_ios_close(handle)
                handle = 0
            }
        }
    }
}
