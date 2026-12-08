import SwiftUI
import AppKit
import WidgetKit

func refresh() async -> Bool {
    await Task.detached {
        guard let script = Bundle.main.url(forResource: "refresh", withExtension: "py") else { return false }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [script.path]
        do { try process.run() } catch { return false }
        process.waitUntilExit()
        WidgetCenter.shared.reloadTimelines(ofKind: "QuotaMonitor")
        return process.terminationStatus == 0
    }.value
}

// MARK: - Native Frosted Glass & Floating Window Host

private struct GlassBackdrop: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = .hudWindow
        view.blendingMode = .behindWindow
        view.state = .active
        view.wantsLayer = true
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        nsView.state = .active
    }
}

private struct FloatingWindowAccessor: NSViewRepresentable {
    let floating: Bool

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async {
            configure(view.window)
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        DispatchQueue.main.async {
            configure(nsView.window)
        }
    }

    private func configure(_ window: NSWindow?) {
        guard let window else { return }
        if window.styleMask != [.borderless] {
            window.styleMask = [.borderless]
        }
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = true
        window.isMovableByWindowBackground = true
        window.level = floating ? .floating : .normal
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        window.setFrameAutosaveName("QuotaMonitorHUD")
        window.invalidateShadow()
    }
}

// MARK: - Compact Floating HUD View

struct Content: View {
    @AppStorage("floatOnTop") private var floatOnTop = true
    @State private var accounts = readAccounts()
    @State private var configured = readConfiguredServices()
    @State private var now = Date.now
    @State private var busy = false
    @State private var error = false
    @State private var hovering = false

    private let cornerRadius: CGFloat = 20

    private var hudSize: CGSize {
        let count = resolvedServiceNames(accounts: accounts, configured: configured).count
        let rows = max(1, (count + 1) / 2)
        let width: CGFloat = count <= 1 ? 216 : 344
        let height: CGFloat = CGFloat(45 + rows * 113 + max(0, rows - 1) * 8)
        return CGSize(width: width, height: height)
    }

    func update() async {
        guard !busy else { return }
        busy = true
        error = !(await refresh())
        accounts = readAccounts()
        configured = readConfiguredServices()
        now = .now
        busy = false
    }

    var body: some View {
        ZStack {
            GlassBackdrop()
                .clipShape(RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))

            BeveledGlassBackground(cornerRadius: cornerRadius, includeMaterial: false)

            VStack(spacing: 8) {
                // Compact HUD header bar
                HStack(spacing: 6) {
                    Image(systemName: "gauge.with.dots.needle.67percent")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.68))

                    Text("QUOTA MONITOR")
                        .font(.system(size: 9.5, weight: .bold, design: .rounded))
                        .tracking(1.1)
                        .foregroundStyle(.white.opacity(0.68))

                    if error {
                        Text("· Refresh failed")
                            .font(.system(size: 9.5, weight: .medium, design: .rounded))
                            .foregroundStyle(Color(red: 1.0, green: 0.45, blue: 0.48))
                    }

                    Spacer()

                    // Float-on-top toggle
                    Button {
                        floatOnTop.toggle()
                    } label: {
                        Image(systemName: floatOnTop ? "pin.fill" : "pin.slash")
                            .font(.system(size: 9.5, weight: .semibold))
                            .foregroundStyle(
                                floatOnTop
                                    ? Color(red: 0.28, green: 0.88, blue: 0.82)
                                    : Color.white.opacity(0.45)
                            )
                            .frame(width: 20, height: 18)
                            .background(
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(Color.white.opacity(floatOnTop ? 0.10 : 0.05))
                            )
                    }
                    .buttonStyle(.plain)
                    .help(floatOnTop ? "Floating above other apps (click to unpin)" : "Click to float above other apps")

                    // Manual refresh
                    Button {
                        Task { await update() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 9.5, weight: .semibold))
                            .foregroundStyle(.white.opacity(busy ? 0.45 : 0.78))
                            .rotationEffect(.degrees(busy ? 360 : 0))
                            .animation(
                                busy ? .linear(duration: 0.9).repeatForever(autoreverses: false) : .default,
                                value: busy
                            )
                            .frame(width: 20, height: 18)
                            .background(
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(Color.white.opacity(0.08))
                            )
                    }
                    .buttonStyle(.plain)
                    .disabled(busy)
                    .help("Refresh quota now")

                    // Close HUD
                    Button {
                        NSApp.terminate(nil)
                    } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 8.5, weight: .bold))
                            .foregroundStyle(.white.opacity(hovering ? 0.75 : 0.35))
                            .frame(width: 18, height: 18)
                            .background(
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(Color.white.opacity(hovering ? 0.09 : 0.03))
                            )
                    }
                    .buttonStyle(.plain)
                    .help("Close Quota Monitor")
                }
                .padding(.horizontal, 2)

                QuotaGrid(accounts: accounts, services: configured, now: now)
            }
            .padding(.horizontal, 10)
            .padding(.top, 9)
            .padding(.bottom, 10)
        }
        .frame(width: hudSize.width, height: hudSize.height)
        .clipShape(RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
        .background(FloatingWindowAccessor(floating: floatOnTop))
        .onHover { hovering = $0 }
        .task { await update() }
        .onReceive(Timer.publish(every: 60, on: .main, in: .common).autoconnect()) { date in
            now = date
            accounts = readAccounts()
            configured = readConfiguredServices()
        }
    }
}

@main struct Monitor {
    static func main() async {
        if CommandLine.arguments.contains("--refresh") { exit(await refresh() ? 0 : 1) }
        MonitorApp.main()
    }
}

struct MonitorApp: App {
    var body: some Scene {
        WindowGroup("Quota Monitor") {
            Content()
        }
        .windowStyle(.hiddenTitleBar)
        .windowResizability(.contentSize)
    }
}
