import AppKit
import MagpieCore
import SwiftUI

struct SettingsView: View {
    @ObservedObject var store: JobsStore
    let command: PipelineCommand
    @State private var current = MagpieSettings()
    @State private var error: String?
    @State private var baseError: String?
    @State private var sheet: KnowledgeBaseSheet.Mode?
    @State private var unlisting: KnowledgeBase?

    var body: some View {
        Form {
            Section("Knowledge bases") {
                ForEach(store.bases.bases) { base in baseRow(base) }
                HStack {
                    Text("New links go into the current one (\u{2713}).").font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Add\u{2026}") { sheet = .add }
                }
                if let baseError {
                    Text(baseError).font(.caption).foregroundStyle(.red)
                }
            }
            Section("Reading") {
                Picker("YouTube sign-in browser", selection: Binding(
                    get: { current.browser },
                    set: { change("browser", [MagpieSettings.setArguments(key: "browser", value: $0)]) }
                )) {
                    Text("Firefox").tag("firefox")
                    Text("Chrome").tag("chrome")
                    Text("Safari").tag("safari")
                }
                Stepper(value: Binding(
                    get: { current.maxParallel },
                    set: { change("max_parallel", [MagpieSettings.setArguments(key: "max_parallel", value: $0)]) }
                ), in: 1...4) {
                    Text("Run at once: \(current.maxParallel)")
                }
                Toggle("Open notes when done", isOn: Binding(
                    get: { current.openWhenDone },
                    set: { change("open_when_done", [MagpieSettings.setArguments(key: "open_when_done", value: $0)]) }
                ))
                if let error = error {
                    Text(error).font(.caption).foregroundStyle(.red)
                }
            }
        }
        .formStyle(.grouped)
        .frame(width: 520)
        .fixedSize(horizontal: false, vertical: true)
        .onAppear { reload() }
        .sheet(item: Binding(get: { sheet.map(SheetBox.init) }, set: { sheet = $0?.mode })) { box in
            KnowledgeBaseSheet(mode: box.mode, defaultParent: defaultParent, command: command) { reload() }
        }
        .confirmationDialog(
            "Unlist \(unlisting?.name ?? "")? Its folder and notes stay on disk.",
            isPresented: Binding(get: { unlisting != nil }, set: { if !$0 { unlisting = nil } }),
            titleVisibility: .visible
        ) {
            Button("Unlist", role: .destructive) { if let base = unlisting { unlist(base) } }
            Button("Cancel", role: .cancel) { unlisting = nil }
        }
    }

    private struct SheetBox: Identifiable {
        let mode: KnowledgeBaseSheet.Mode
        var id: String {
            if case .edit(let base) = mode { return "edit-\(base.id)" }
            return "add"
        }
    }

    /// A new knowledge base's folder goes beside AI Corporate's.
    private var defaultParent: String {
        let builtin = store.bases.bases.first(where: { $0.builtin })?.path ?? current.kbDir
        return ((builtin as NSString).expandingTildeInPath as NSString).deletingLastPathComponent
    }

    private func baseRow(_ base: KnowledgeBase) -> some View {
        let isCurrent = base.id == store.bases.current
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: "checkmark").opacity(isCurrent ? 1 : 0).foregroundStyle(Color.accentColor)
            VStack(alignment: .leading, spacing: 2) {
                Text(base.name).fontWeight(isCurrent ? .semibold : .regular)
                Text(base.path).font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle).help(base.path)
            }
            Spacer()
            if !isCurrent {
                Button("Make current") {
                    baseError = nil
                    BaseActions.use(base.id, surface: "settings", store: store, command: command) { baseError = $0 }
                }
            }
            Button("Edit\u{2026}") { sheet = .edit(base) }
            if !base.builtin {
                Button("Unlist") { unlisting = base }
            }
        }
    }

    private func unlist(_ base: KnowledgeBase) {
        let command = command
        unlisting = nil
        baseError = nil
        Task.detached {
            let failure = command.removeBase(id: base.id)
            await MainActor.run {
                baseError = failure
                reload()
            }
        }
    }

    private func reload() {
        let command = command
        Task.detached {
            let loaded = command.loadSettings()
            let bases = command.loadBases(kbDir: loaded.kbDir)
            await MainActor.run { current = loaded; store.applySettings(loaded); store.applyBases(bases) }
        }
    }

    private func change(_ key: String, _ argumentLists: [[String]]) {
        let command = command
        error = nil
        Task.detached {
            var message: String?
            for arguments in argumentLists {
                if let m = command.setSetting(arguments: arguments) { message = m; break }
            }
            let loaded = command.loadSettings()
            let failure = message
            await MainActor.run {
                error = failure
                current = loaded
                store.applySettings(loaded)
                if failure == nil { settingsChanged(key, loaded) }
            }
        }
    }

    private func settingsChanged(_ key: String, _ s: MagpieSettings) {
        var props: [String: AnalyticsValue] = ["key": .string(key)]
        if key == "browser" { props["browser"] = .string(s.browser) }
        if key == "max_parallel" { props["max_parallel"] = .int(s.maxParallel) }
        Analytics.track("settings_changed", props)
    }
}
