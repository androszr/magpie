import AppKit
import MagpieCore
import SwiftUI

struct PopoverView: View {
    @ObservedObject var store: JobsStore
    @Environment(\.openWindow) private var openWindow
    @State private var noKnowledgeBase = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField("Paste an article or YouTube link, or a video file", text: $store.draft)
                .textFieldStyle(.roundedBorder)
                .onSubmit { if store.canIngest { store.ingest() } }
            HStack {
                Button("Ingest") { store.ingest() }
                    .disabled(!store.canIngest)
                    .keyboardShortcut(.defaultAction)
                Spacer()
            }
            if !store.jobs.isEmpty {
                Divider()
                ForEach(store.jobs.prefix(8)) { job in
                    JobRow(job: job, store: store, openDoctor: { show("doctor") })
                }
            }
            Divider()
            if noKnowledgeBase {
                Text("No knowledge base yet \u{2014} paste a link to start one.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                Button("Open knowledge base") { noKnowledgeBase = !store.openKnowledgeBase() }
                Button("Doctor\u{2026}") { show("doctor") }
                Button("Settings\u{2026}") { show("settings") }
                Spacer()
                Button("Quit") { NSApplication.shared.terminate(nil) }
            }
            .buttonStyle(.link)
            .font(.caption)
        }
        .padding(12)
        .frame(width: 360)
        .background(WindowVisibility(
            onShown: { store.panelShown(clipboard: { Self.clipboardText() }) },
            onHidden: { store.panelHidden() }
        ))
        .onAppear { store.panelShown(clipboard: { Self.clipboardText() }) }
    }

    private func show(_ id: String) {
        openWindow(id: id)
        NSApp.activate(ignoringOtherApps: true)
    }

    private static func clipboardText() -> String? {
        let pb = NSPasteboard.general
        if let urls = pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL],
           let first = urls.first {
            return first.path
        }
        return pb.string(forType: .string)
    }
}

private struct JobRow: View {
    let job: Job
    @ObservedObject var store: JobsStore
    let openDoctor: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(job.title ?? job.input).lineLimit(1).truncationMode(.middle)
                Spacer()
                if job.state == .queued || job.state == .running {
                    Button { store.cancel(job) } label: { Image(systemName: "xmark.circle") }
                        .buttonStyle(.borderless)
                        .help("Cancel")
                }
            }
            HStack {
                statusLine
                Spacer()
                if case .succeeded = job.state {
                    if store.canOpenNote(job) {
                        Button("Open note") { store.openNote(job) }.font(.caption)
                    } else {
                        Text("Note not found").font(.caption).foregroundStyle(.secondary)
                    }
                }
                if case .failed = job.state {
                    Button("Doctor") { openDoctor() }.buttonStyle(.link).font(.caption)
                }
            }
        }
        .padding(4)
        .background(store.highlightedJobID == job.id ? Color.yellow.opacity(0.25) : Color.clear)
        .contentShape(Rectangle())
        .onTapGesture { if case .succeeded = job.state { store.openNote(job) } }
    }

    @ViewBuilder private var statusLine: some View {
        switch job.state {
        case .queued:
            Text("Waiting").font(.caption).foregroundStyle(.secondary)
        case .running:
            TimelineView(.periodic(from: .now, by: 1)) { context in
                let seconds = Int(context.date.timeIntervalSince(job.startedAt ?? job.createdAt))
                Text("\(stageText(job.latestStage)) \u{00B7} \(formatElapsed(seconds))")
                    .font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
        case .succeeded:
            Text("Done").font(.caption).foregroundStyle(.secondary)
        case .cancelled:
            Text("Cancelled").font(.caption).foregroundStyle(.secondary)
        case .failed(let reason):
            Text(reason.plainText).font(.caption).foregroundStyle(.secondary)
        }
    }
}

/// Reports each time the popover's own window becomes or stops being the key window,
/// because a MenuBarExtra window is kept and `onAppear` fires only on the first open.
private struct WindowVisibility: NSViewRepresentable {
    let onShown: () -> Void
    let onHidden: () -> Void

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        let center = NotificationCenter.default
        context.coordinator.tokens = [
            center.addObserver(forName: NSWindow.didBecomeKeyNotification, object: nil, queue: .main) { note in
                if (note.object as? NSWindow) === view.window { onShown() }
            },
            center.addObserver(forName: NSWindow.didResignKeyNotification, object: nil, queue: .main) { note in
                if (note.object as? NSWindow) === view.window { onHidden() }
            },
        ]
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator {
        var tokens: [NSObjectProtocol] = []
        deinit { tokens.forEach { NotificationCenter.default.removeObserver($0) } }
    }
}
