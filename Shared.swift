import SwiftUI
import Darwin

struct Limit: Decodable {
    let percent: Int
    let reset: Double?
}

struct Account: Decodable {
    let rows: [String: Limit]
    let updated: Double?
    let failed: Bool
}

typealias Accounts = [String: Account]

struct ServiceConfig: Decodable {
    let name: String
    let enabled: Bool?
}

struct AppConfig: Decodable {
    let services: [ServiceConfig]
}

private func supportDirectory() -> URL? {
    guard let directory = getpwuid(getuid())?.pointee.pw_dir else { return nil }
    return URL(fileURLWithPath: String(cString: directory))
        .appendingPathComponent("Library/Application Support/QuotaWidget")
}

func readAccounts() -> Accounts {
    guard let url = supportDirectory()?.appendingPathComponent("quota.json"),
          let data = try? Data(contentsOf: url) else { return [:] }
    return (try? JSONDecoder().decode(Accounts.self, from: data)) ?? [:]
}

func readConfiguredServices() -> [String] {
    guard let url = supportDirectory()?.appendingPathComponent("config.json"),
          let data = try? Data(contentsOf: url),
          let config = try? JSONDecoder().decode(AppConfig.self, from: data) else { return [] }
    var seen = Set<String>()
    var names: [String] = []
    for service in config.services where service.enabled ?? true {
        let trimmed = service.name.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty && seen.insert(trimmed).inserted {
            names.append(trimmed)
        }
    }
    return names
}

func resolvedServiceNames(accounts: Accounts, configured: [String]) -> [String] {
    if !configured.isEmpty { return configured }
    if !accounts.isEmpty {
        let legacy = ["Codex", "Gemini"].filter { accounts[$0] != nil }
        let others = accounts.keys.filter { !legacy.contains($0) }.sorted()
        return legacy + others
    }
    return ["Codex", "Gemini"]
}

// MARK: - Formatting & Palette

enum QuotaStyle {
    static func meterColors(for percent: Int?) -> [Color] {
        guard let percent else {
            return [Color.white.opacity(0.22), Color.white.opacity(0.14)]
        }
        switch percent {
        case 60...100:
            return [Color(red: 0.20, green: 0.86, blue: 0.62), Color(red: 0.16, green: 0.82, blue: 0.94)]
        case 30..<60:
            return [Color(red: 0.98, green: 0.76, blue: 0.22), Color(red: 0.96, green: 0.56, blue: 0.16)]
        default:
            return [Color(red: 1.00, green: 0.42, blue: 0.48), Color(red: 0.92, green: 0.24, blue: 0.30)]
        }
    }

    static func accentColor(for percent: Int?) -> Color {
        meterColors(for: percent).first ?? Color.white.opacity(0.35)
    }

    static func shortLabel(for key: String) -> String {
        switch key {
        case "5 hours": return "5H"
        case "Week": return "WK"
        default: return String(key.uppercased().prefix(6))
        }
    }

    static func compactReset(_ reset: Double?, now: Date) -> String {
        guard let reset else { return "—" }
        let date = Date(timeIntervalSince1970: reset)
        let calendar = Calendar.current
        if calendar.isDate(date, inSameDayAs: now) {
            return date.formatted(.dateTime.hour().minute())
        }
        return date.formatted(.dateTime.weekday(.abbreviated).hour())
    }

    static func statusInfo(for account: Account?, now: Date) -> (color: Color, label: String) {
        guard let account else {
            return (Color.white.opacity(0.35), "No data")
        }
        if let stamp = account.updated {
            let age = max(0, now.timeIntervalSince1970 - stamp)
            let stale = account.failed || age > 1800
            if stale {
                return (Color(red: 0.98, green: 0.72, blue: 0.22), account.failed ? "Stale" : "Old")
            }
            if age < 90 {
                return (Color(red: 0.24, green: 0.88, blue: 0.58), "Live")
            }
            let mins = Int(age / 60)
            return (Color(red: 0.24, green: 0.88, blue: 0.58), "\(mins)m")
        }
        if account.failed {
            return (Color(red: 0.98, green: 0.36, blue: 0.42), "Error")
        }
        return (Color.white.opacity(0.35), "Idle")
    }
}

// MARK: - Beveled Glass Surface

struct BeveledGlassBackground: View {
    var cornerRadius: CGFloat = 20
    var includeMaterial: Bool = true

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        ZStack {
            if includeMaterial {
                shape.fill(.ultraThinMaterial)
            }

            // Deep tinted glass wash for high legibility on any wallpaper/window
            shape.fill(
                LinearGradient(
                    colors: [
                        Color(red: 0.14, green: 0.17, blue: 0.22).opacity(0.76),
                        Color(red: 0.08, green: 0.10, blue: 0.14).opacity(0.84)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            )

            // Top-left crystal specular sheen
            shape.fill(
                LinearGradient(
                    colors: [
                        Color.white.opacity(0.18),
                        Color.white.opacity(0.05),
                        Color.clear
                    ],
                    startPoint: .topLeading,
                    endPoint: UnitPoint(x: 0.55, y: 0.55)
                )
            )

            // Subtle bottom-edge upward bounce light
            shape.fill(
                LinearGradient(
                    colors: [
                        Color.clear,
                        Color.white.opacity(0.04)
                    ],
                    startPoint: UnitPoint(x: 0.5, y: 0.72),
                    endPoint: .bottom
                )
            )

            // Inner recessed bevel rim (counter-phase light for 3D chamfer)
            shape
                .inset(by: 1.5)
                .strokeBorder(
                    LinearGradient(
                        colors: [
                            Color.black.opacity(0.38),
                            Color.black.opacity(0.10),
                            Color.white.opacity(0.16)
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 1
                )

            // Outer sharp chamfered glass edge
            shape
                .strokeBorder(
                    LinearGradient(
                        colors: [
                            Color.white.opacity(0.58),
                            Color.white.opacity(0.18),
                            Color.black.opacity(0.42),
                            Color.white.opacity(0.22)
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 1.25
                )
        }
    }
}

// MARK: - Dashboard Meter Gauge

private struct MeterArc: Shape {
    var progress: Double // 0...1
    let startAngle: Double = 155
    let sweepAngle: Double = 230

    func path(in rect: CGRect) -> Path {
        let clamped = min(max(progress, 0), 1)
        let center = CGPoint(x: rect.midX, y: rect.midY)
        let radius = min(rect.width, rect.height) / 2
        var path = Path()
        path.addArc(
            center: center,
            radius: radius,
            startAngle: .degrees(startAngle),
            endAngle: .degrees(startAngle + sweepAngle * clamped),
            clockwise: false
        )
        return path
    }
}

struct DashboardGauge: View {
    let label: String
    let limit: Limit?
    let now: Date

    private let diameter: CGFloat = 58
    private let trackWidth: CGFloat = 5.5
    private let startDeg: Double = 155
    private let sweepDeg: Double = 230

    var body: some View {
        let fraction = limit.map { min(max(Double($0.percent) / 100.0, 0), 1) } ?? 0
        let colors = QuotaStyle.meterColors(for: limit?.percent)
        let accent = QuotaStyle.accentColor(for: limit?.percent)

        VStack(spacing: 2) {
            ZStack {
                // Subtle tick marks around outer rim
                Canvas { context, size in
                    let center = CGPoint(x: size.width / 2, y: size.height / 2)
                    let outerR = diameter / 2 + 1.5
                    let innerR = outerR - 3.0
                    let ticks = 8
                    for i in 0...ticks {
                        let t = Double(i) / Double(ticks)
                        let deg = startDeg + sweepDeg * t
                        let rad = deg * .pi / 180
                        let p1 = CGPoint(x: center.x + cos(rad) * innerR, y: center.y + sin(rad) * innerR)
                        let p2 = CGPoint(x: center.x + cos(rad) * outerR, y: center.y + sin(rad) * outerR)
                        var tick = Path()
                        tick.move(to: p1)
                        tick.addLine(to: p2)
                        let lit = limit != nil && t <= fraction + 0.001
                        context.stroke(
                            tick,
                            with: .color(lit ? Color.white.opacity(0.45) : Color.white.opacity(0.12)),
                            lineWidth: (i % 4 == 0) ? 1.2 : 0.8
                        )
                    }
                }
                .frame(width: diameter + 6, height: diameter + 6)

                // Recessed dark track
                MeterArc(progress: 1.0)
                    .stroke(
                        Color.black.opacity(0.42),
                        style: StrokeStyle(lineWidth: trackWidth, lineCap: .round)
                    )
                    .frame(width: diameter - 7, height: diameter - 7)

                MeterArc(progress: 1.0)
                    .stroke(
                        Color.white.opacity(0.08),
                        style: StrokeStyle(lineWidth: 1, lineCap: .round)
                    )
                    .frame(width: diameter - 7, height: diameter - 7)

                // Active glowing meter arc
                if limit != nil, fraction > 0 {
                    MeterArc(progress: fraction)
                        .stroke(
                            LinearGradient(colors: colors, startPoint: .leading, endPoint: .trailing),
                            style: StrokeStyle(lineWidth: trackWidth, lineCap: .round)
                        )
                        .shadow(color: accent.opacity(0.55), radius: 4, x: 0, y: 0)
                        .frame(width: diameter - 7, height: diameter - 7)

                    // Illuminated needle-tip indicator bead
                    let arcRadius = (diameter - 7) / 2
                    let tipRad = (startDeg + sweepDeg * fraction) * .pi / 180
                    Circle()
                        .fill(Color.white)
                        .frame(width: 4.5, height: 4.5)
                        .shadow(color: accent.opacity(0.9), radius: 3)
                        .offset(x: cos(tipRad) * arcRadius, y: sin(tipRad) * arcRadius)
                }

                // Center percentage readout
                VStack(spacing: 0) {
                    if let percent = limit?.percent {
                        HStack(alignment: .firstTextBaseline, spacing: 0.5) {
                            Text("\(percent)")
                                .font(.system(size: 16, weight: .bold, design: .rounded))
                                .monospacedDigit()
                                .foregroundStyle(.white)
                            Text("%")
                                .font(.system(size: 8.5, weight: .semibold, design: .rounded))
                                .foregroundStyle(.white.opacity(0.62))
                        }
                    } else {
                        Text("—")
                            .font(.system(size: 15, weight: .semibold, design: .rounded))
                            .foregroundStyle(.white.opacity(0.4))
                    }
                }
                .offset(y: -1)

                // Window pill nestled in the lower gauge opening
                Text(label)
                    .font(.system(size: 8.5, weight: .bold, design: .rounded))
                    .tracking(0.6)
                    .foregroundStyle(.white.opacity(0.74))
                    .padding(.horizontal, 5)
                    .padding(.vertical, 1)
                    .background(
                        Capsule()
                            .fill(Color.white.opacity(0.08))
                            .overlay(Capsule().strokeBorder(Color.white.opacity(0.14), lineWidth: 0.6))
                    )
                    .offset(y: diameter / 2 - 7)
            }
            .frame(width: diameter + 6, height: diameter + 2)

            // Compact reset timestamp underneath
            Text(QuotaStyle.compactReset(limit?.reset, now: now))
                .font(.system(size: 9.5, weight: .medium, design: .rounded))
                .monospacedDigit()
                .foregroundStyle(.white.opacity(0.56))
                .lineLimit(1)
                .minimumScaleFactor(0.85)
        }
        .frame(maxWidth: .infinity)
    }
}

// MARK: - Provider Cluster Well

struct ProviderCluster: View {
    let name: String
    let account: Account?
    let now: Date

    var body: some View {
        let status = QuotaStyle.statusInfo(for: account, now: now)
        let rows = account?.rows ?? [:]
        let usesStandard = rows["5 hours"] != nil || rows["Week"] != nil
        let gaugeKeys: [(label: String, key: String)] = usesStandard
            ? [("5H", "5 hours"), ("WK", "Week")]
            : rows.keys.sorted().prefix(2).map { (QuotaStyle.shortLabel(for: $0), $0) }
        let shownKeys = Set(gaugeKeys.map { $0.key })
        let extras = rows.keys.filter { !shownKeys.contains($0) }.sorted()

        VStack(spacing: 6) {
            // Provider header bar
            HStack(spacing: 5) {
                Circle()
                    .fill(status.color)
                    .frame(width: 5.5, height: 5.5)
                    .shadow(color: status.color.opacity(0.8), radius: 2.5)
                Text(name)
                    .font(.system(size: 11.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.92))
                    .lineLimit(1)
                Spacer(minLength: 2)
                Text(status.label)
                    .font(.system(size: 9.5, weight: .medium, design: .rounded))
                    .monospacedDigit()
                    .foregroundStyle(.white.opacity(0.50))
            }
            .padding(.horizontal, 2)

            if account == nil || rows.isEmpty {
                VStack(spacing: 4) {
                    Image(systemName: account?.failed == true ? "exclamationmark.triangle" : "gauge.with.dots.needle.33percent")
                        .font(.system(size: 16, weight: .medium))
                        .foregroundStyle(.white.opacity(0.45))
                    Text(account?.failed == true ? "Check service setup" : "Open Quota Monitor")
                        .font(.system(size: 9.5, weight: .medium, design: .rounded))
                        .foregroundStyle(.white.opacity(0.55))
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity, minHeight: 74)
            } else {
                HStack(spacing: 4) {
                    ForEach(gaugeKeys, id: \.key) { item in
                        DashboardGauge(label: item.label, limit: rows[item.key], now: now)
                    }
                }
                if !extras.isEmpty {
                    HStack(spacing: 6) {
                        ForEach(extras, id: \.self) { key in
                            if let limit = rows[key] {
                                Text("\(QuotaStyle.shortLabel(for: key)) \(limit.percent)%")
                                    .font(.system(size: 9, weight: .semibold, design: .rounded))
                                    .monospacedDigit()
                                    .foregroundStyle(.white.opacity(0.72))
                            }
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(
            RoundedRectangle(cornerRadius: 13, style: .continuous)
                .fill(Color.black.opacity(0.22))
                .overlay(
                    RoundedRectangle(cornerRadius: 13, style: .continuous)
                        .strokeBorder(
                            LinearGradient(
                                colors: [
                                    Color.black.opacity(0.35),
                                    Color.white.opacity(0.14)
                                ],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            ),
                            lineWidth: 0.8
                        )
                )
        )
    }
}

// MARK: - Shared Compact Quota Dashboard

struct QuotaGrid: View {
    let accounts: Accounts
    var services: [String] = []
    let now: Date

    var body: some View {
        let names = resolvedServiceNames(accounts: accounts, configured: services)
        let rows = stride(from: 0, to: names.count, by: 2).map { index in
            Array(names[index..<min(index + 2, names.count)])
        }

        VStack(spacing: 8) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                HStack(spacing: 8) {
                    ForEach(row, id: \.self) { name in
                        ProviderCluster(name: name, account: accounts[name], now: now)
                    }
                }
            }
        }
    }
}
