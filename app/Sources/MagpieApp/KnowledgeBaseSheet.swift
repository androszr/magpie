import AppKit
import MagpieCore
import SwiftUI

/// The knowledge-base commands the windows share. Every command runs off the main actor;
/// the store is updated back on it.
@MainActor
enum BaseActions {
    /// Bumped by every load: only the newest answer is applied, so quick switches in a row
    /// never end on an older list.
    private static var generation = 0

    private static func next() -> Int {
        generation += 1
        return generation
    }

    /// Read `magpie kb list --json` again and hand it to the store.
    static func reload(_ store: JobsStore, _ command: PipelineCommand, then done: (@MainActor () -> Void)? = nil) {
        let kbDir = store.settings.kbDir
        let mine = next()
        Task.detached {
            let loaded = command.loadBases(kbDir: kbDir)
            await MainActor.run {
                if mine == generation { store.applyBases(loaded) }
                done?()
            }
        }
    }

    /// Make `id` the current knowledge base (`magpie kb use`), then reload. `surface` names the
    /// window it was chosen in, for the anonymous count.
    static func use(_ id: String, surface: String, store: JobsStore, command: PipelineCommand,
                    failed: ((String) -> Void)? = nil) {
        guard id != store.bases.current else { return }
        let kbDir = store.settings.kbDir
        let mine = next()
        Task.detached {
            let error = command.useBase(id: id)
            let loaded = command.loadBases(kbDir: kbDir)
            await MainActor.run {
                if mine == generation { store.applyBases(loaded) }
                if let error {
                    failed?(error)
                } else {
                    Analytics.track("kb_base_switched", ["surface": .string(surface), "bases_count": .int(loaded.count)])
                }
            }
        }
    }
}

/// Add a knowledge base, or edit one: its name, folder, what it is about and its topics
/// (one per line). AI Corporate's purpose and topics are built in, so only its name and
/// folder can change here.
struct KnowledgeBaseSheet: View {
    enum Mode: Equatable {
        case add
        case edit(KnowledgeBase)
    }

    let mode: Mode
    /// Where a new knowledge base's folder goes when none is chosen: beside AI Corporate's.
    let defaultParent: String
    let command: PipelineCommand
    let onDone: () -> Void
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var folder: String?
    @State private var about = ""
    @State private var topicsText = ""
    @State private var error: String?
    @State private var busy = false

    private var editing: KnowledgeBase? {
        if case .edit(let base) = mode { return base }
        return nil
    }

    private var builtin: Bool { editing?.builtin ?? false }
    private var topics: [String] { KnowledgeBaseArguments.topicLines(topicsText) }

    private var shownFolder: String {
        if let folder { return folder }
        if let editing { return editing.path }
        let trimmed = name.trimmingCharacters(in: .whitespaces)
        let leaf = trimmed.isEmpty ? "<name>" : trimmed.replacingOccurrences(of: "/", with: "-").replacingOccurrences(of: ":", with: "-")
        return (defaultParent as NSString).appendingPathComponent(leaf)
    }

    private var canSave: Bool {
        !busy && !name.trimmingCharacters(in: .whitespaces).isEmpty && name.count <= 60
            && (builtin || topics.count <= 12) && about.count <= 600
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(editing == nil ? "Add a knowledge base" : "Edit \(editing?.name ?? "")")
                .font(.headline)
            Form {
                TextField("Name", text: $name, prompt: Text("Cooking"))
                LabeledContent("Folder") {
                    HStack {
                        Text(shownFolder).lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary)
                            .help(shownFolder)
                        Spacer()
                        Button("Choose\u{2026}") { chooseFolder() }
                    }
                }
                if builtin {
                    Text("AI Corporate keeps its built-in purpose and its five topics.")
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("What is it about?")
                        TextField("", text: $about, prompt: Text("Recipes and techniques for cooking at home"), axis: .vertical)
                            .lineLimit(2...4)
                    }
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Topics, one per line (1 to 12)")
                        TextEditor(text: $topicsText)
                            .font(.body)
                            .frame(minHeight: 90, maxHeight: 140)
                            .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Color.secondary.opacity(0.3)))
                        if topics.count > 12 {
                            Text("At most 12 topics.").font(.caption).foregroundStyle(.red)
                        } else if topics.isEmpty {
                            Text("No topics: every note goes under General.").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            if let error {
                Text(error).font(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button(editing == nil ? "Add" : "Save") { save() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!canSave)
            }
        }
        .padding(20)
        .frame(width: 460)
        .onAppear {
            guard let editing else { return }
            name = editing.name
            about = editing.about
            topicsText = editing.topics.map(\.name).joined(separator: "\n")
        }
    }

    private func chooseFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Choose"
        // Editing: open beside the base's own folder. Adding: open the folder new bases go in.
        panel.directoryURL = editing.map { URL(fileURLWithPath: ($0.path as NSString).expandingTildeInPath).deletingLastPathComponent() }
            ?? URL(fileURLWithPath: (defaultParent as NSString).expandingTildeInPath)
        NSApp.activate(ignoringOtherApps: true)
        if panel.runModal() == .OK, let url = panel.url { folder = url.path }
    }

    private func save() {
        let command = command
        let name = name.trimmingCharacters(in: .whitespaces)
        let about = about.trimmingCharacters(in: .whitespacesAndNewlines)
        let topics = topics
        let folder = folder
        let editing = editing
        busy = true
        error = nil
        Task.detached {
            var message: String?
            var renamed = false
            if let base = editing {
                if name != base.name {
                    message = command.renameBase(id: base.id, name: name)
                    renamed = message == nil
                }
                if message == nil {
                    let newPath = folder.flatMap { $0 == base.path ? nil : $0 }
                    if base.builtin {
                        if let newPath { message = command.editBase(id: base.id, about: nil, topics: nil, path: newPath) }
                    } else {
                        let newAbout: String? = about == base.about ? nil : about
                        let newTopics: [String]? = topics == base.topics.map(\.name)
                            ? nil : KnowledgeBaseArguments.editTopics(topics)
                        if newAbout != nil || newTopics != nil || newPath != nil {
                            message = command.editBase(id: base.id, about: newAbout, topics: newTopics, path: newPath)
                        }
                    }
                }
            } else {
                message = command.addBase(name: name, path: folder, about: about, topics: topics)
            }
            // A rename that went through before a later change failed has been saved: say so.
            let didRename = renamed
            let failure = message.map { didRename ? "Renamed to \(name), but the other changes were not saved: \($0)" : $0 }
            await MainActor.run {
                busy = false
                if let failure {
                    if didRename { onDone() }
                    error = failure
                } else {
                    onDone()
                    dismiss()
                }
            }
        }
    }
}
