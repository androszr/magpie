import AppKit
import MagpieCore
import SwiftUI

struct SettingsView: View {
    @ObservedObject var store: JobsStore
    let command: PipelineCommand
    @State private var current = MagpieSettings()
    @State private var error: String?

    var body: some View {
        Form {
            HStack {
                Text("Knowledge base")
                Text(current.kbDir).lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary)
                Spacer()
                Button("Choose\u{2026}") { chooseFolder() }
            }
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
        .padding(20)
        .frame(width: 440)
        .onAppear { reload() }
    }

    private func reload() {
        let command = command
        Task.detached {
            let loaded = command.loadSettings()
            await MainActor.run { current = loaded; store.applySettings(loaded) }
        }
    }

    private func chooseFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Choose"
        panel.directoryURL = current.kbURL.deletingLastPathComponent()
        NSApp.activate(ignoringOtherApps: true)
        if panel.runModal() == .OK, let url = panel.url {
            change("kb_dir", [MagpieSettings.setArguments(key: "kb_dir", value: url.path)])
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
