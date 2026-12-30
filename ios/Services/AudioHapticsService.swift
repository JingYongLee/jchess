import AVFoundation
import UIKit

/// 4-node procedural AVAudioEngine chess SFX synthesizer + UIKit haptic feedback.
final class AudioHapticsService {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let format = AVAudioFormat(standardFormatWithSampleRate: 44100.0, channels: 1)!
    private var started = false
    private let lightImpact = UIImpactFeedbackGenerator(style: .light)
    private let mediumImpact = UIImpactFeedbackGenerator(style: .medium)
    private let notifFeedback = UINotificationFeedbackGenerator()

    init() {
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: format)
        engine.mainMixerNode.outputVolume = 0.35
    }

    private func ensureStarted() {
        guard !started else { return }
        do {
            try AVAudioSession.sharedInstance().setCategory(.ambient, options: [.mixWithOthers])
            try engine.start()
            started = true
        } catch {
            NSLog("jchess iOS audio start failed: %@", error.localizedDescription)
        }
    }

    func playSfx(_ name: String) {
        ensureStarted()
        let freq: Double
        let dur: Double
        switch name {
        case "capture":
            freq = 280.0; dur = 0.065
            mediumImpact.impactOccurred()
        case "check":
            freq = 560.0; dur = 0.095
            notifFeedback.notificationOccurred(.warning)
        case "castle":
            freq = 360.0; dur = 0.080
            lightImpact.impactOccurred()
        case "game_end":
            freq = 440.0; dur = 0.140
            notifFeedback.notificationOccurred(.success)
        default:
            freq = 320.0; dur = 0.045
            lightImpact.impactOccurred()
        }
        guard started else { return }
        let frameCount = AVAudioFrameCount(44100.0 * dur)
        guard let buf = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frameCount) else { return }
        buf.frameLength = frameCount
        if let ch = buf.floatChannelData?[0] {
            for i in 0..<Int(frameCount) {
                let t = Double(i) / 44100.0
                let env = Float(exp(-t * 38.0))
                ch[i] = sin(Float(2.0 * Double.pi * freq * t)) * env * 0.45
            }
        }
        player.scheduleBuffer(buf, completionHandler: nil)
        if !player.isPlaying {
            player.play()
        }
    }
}
