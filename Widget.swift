import WidgetKit
import SwiftUI

struct Entry: TimelineEntry {
    let date: Date
    let accounts: Accounts
    let services: [String]
}

struct Provider: TimelineProvider {
    private func sampleAccounts() -> Accounts {
        let now = Date().timeIntervalSince1970
        return [
            "Codex": Account(
                rows: [
                    "5 hours": Limit(percent: 84, reset: now + 7200),
                    "Week": Limit(percent: 48, reset: now + 259200)
                ],
                updated: now,
                failed: false
            ),
            "Gemini": Account(
                rows: [
                    "5 hours": Limit(percent: 92, reset: now + 10800),
                    "Week": Limit(percent: 76, reset: now + 345600)
                ],
                updated: now,
                failed: false
            )
        ]
    }

    func placeholder(in context: Context) -> Entry {
        Entry(date: .now, accounts: sampleAccounts(), services: ["Codex", "Gemini"])
    }

    func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) {
        let live = readAccounts()
        let configured = readConfiguredServices()
        if context.isPreview && live.isEmpty && configured.isEmpty {
            completion(Entry(date: .now, accounts: sampleAccounts(), services: ["Codex", "Gemini"]))
            return
        }
        completion(Entry(date: .now, accounts: live, services: configured))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
        let entry = Entry(date: .now, accounts: readAccounts(), services: readConfiguredServices())
        completion(Timeline(entries: [entry], policy: .after(.now.addingTimeInterval(900))))
    }
}

private struct WidgetContent: View {
    @Environment(\.widgetFamily) private var family
    let entry: Entry

    var body: some View {
        // shortcut: systemMedium caps at 2 services and systemLarge at 6, add widget family selection when users want more in widgets
        let cap = family == .systemLarge ? 6 : 2
        let visible = Array(resolvedServiceNames(accounts: entry.accounts, configured: entry.services).prefix(cap))

        VStack(spacing: 6) {
            HStack(spacing: 5) {
                Image(systemName: "gauge.with.dots.needle.67percent")
                    .font(.system(size: 9.5, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.68))
                Text("QUOTA MONITOR")
                    .font(.system(size: 9, weight: .bold, design: .rounded))
                    .tracking(1.1)
                    .foregroundStyle(.white.opacity(0.68))
                Spacer()
            }
            .padding(.horizontal, 2)

            QuotaGrid(accounts: entry.accounts, services: visible, now: entry.date)
        }
        .padding(.horizontal, 10)
        .padding(.top, 9)
        .padding(.bottom, 10)
        .containerBackground(for: .widget) {
            BeveledGlassBackground(cornerRadius: 22, includeMaterial: true)
        }
    }
}

@main struct QuotaWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "QuotaMonitor", provider: Provider()) { entry in
            WidgetContent(entry: entry)
        }
        .contentMarginsDisabled()
        .configurationDisplayName("Quota Monitor")
        .description("Compact beveled-glass dashboard meters for remaining AI service capacity.")
        .supportedFamilies([.systemMedium, .systemLarge])
    }
}
