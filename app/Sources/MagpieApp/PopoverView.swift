import AppKit
import MagpieCore
import SwiftUI

struct PopoverView: View {
    @ObservedObject var store: JobsStore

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
                Button("Quit") { NSApplication.shared.terminate(nil) }
            }
            if !store.jobs.isEmpty {
                Divider()
                ForEach(store.jobs.prefix(5)) { job in
                    JobRow(job: job, store: store)
                }
            }
        }
        .padding(12)
        .frame(width: 340)
        .background(WindowVisibility(
            onShown: { store.panelShown(clipboard: { Self.clipboardText() }) },
            onHidden: { store.panelHidden() }
        ))
        .onAppear { store.panelShown(clipboard: { Self.clipboardText() }) }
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

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(job.title ?? job.input).lineLimit(1).truncationMode(.middle)
            HStack {
                Text(label).font(.caption).foregroundStyle(.secondary)
                Spacer()
                if case .succeeded = job.state {
                    if store.canOpenNote(job) {
                        Button("Open note") { store.openNote(job) }.font(.caption)
                    } else {
                        Text("Note not found").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private var label: String {
        switch job.state {
        case .queued: return "Waiting"
        case .running: return "Working…"
        case .succeeded: return "Done"
        case .failed(let reason): return reason.plainText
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
