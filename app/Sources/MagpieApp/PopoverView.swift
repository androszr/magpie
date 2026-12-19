import AppKit
import MagpieCore
import SwiftUI

struct PopoverView: View {
    @ObservedObject var store: JobsStore
    @Environment(\.openWindow) private var openWindow
    @State private var noKnowledgeBase = false
    @State private var terminalError: String?
    @State private var rebuilding = RebuildController.shared.isBuilding
    @FocusState private var fieldFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Rectangle().fill(Signal.line).frame(height: 1)
            VStack(alignment: .leading, spacing: Signal.Space.md) {
                inputWell
                Button {
                    store.ingest()
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "tray.and.arrow.down.fill")
                        Text("Ingest")
                        Text("\u{21A9}").font(Signal.mono(11)).opacity(0.6)
                    }
                }
                .buttonStyle(SignalButton(variant: .primary, size: 13, fullWidth: true))
                .disabled(!store.canIngest)
                .keyboardShortcut(.defaultAction)
                jobsSection
            }
            .padding(Signal.Space.md)
            Rectangle().fill(Signal.line).frame(height: 1)
            footer
        }
        .frame(width: 380)
        .background(Signal.canvas)
        .environment(\.colorScheme, .dark)
        .background(WindowVisibility(
            onShown: { store.panelShown(clipboard: { Self.clipboardText() }); fieldFocused = true },
            onHidden: { store.panelHidden() }
        ))
        .onAppear { store.panelShown(clipboard: { Self.clipboardText() }); fieldFocused = true }
        .onReceive(NotificationCenter.default.publisher(for: RebuildController.changed)) { _ in
            rebuilding = RebuildController.shared.isBuilding
        }
    }

    // MARK: header

    private var header: some View {
        HStack(spacing: Signal.Space.sm) {
            Image(systemName: "bird.fill")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(Signal.accent)
            Text("Magpie").font(Signal.prose(15, weight: .semibold)).foregroundStyle(Signal.text)
            Spacer()
            statusPill
        }
        .padding(.horizontal, Signal.Space.md)
        .padding(.vertical, 10)
        .background(Signal.surface)
    }

    private var statusPill: some View {
        let running = store.runningCount, queued = store.queuedCount
        let busy = running + queued > 0
        let words: String = rebuilding ? "rebuilding"
            : busy ? (queued > 0 ? "\(running) running \u{00B7} \(queued) waiting" : "\(running) running")
            : "idle"
        let tint = rebuilding ? Signal.attention : (busy ? Signal.accent : Signal.subtle)
        return HStack(spacing: 5) {
            Circle().fill(tint).frame(width: 6, height: 6)
            Text(words).font(Signal.mono(11)).foregroundStyle(tint)
        }
        .padding(.horizontal, 8).padding(.vertical, 3)
        .background(Capsule().fill(tint.opacity(0.12)))
        .overlay(Capsule().strokeBorder(tint.opacity(0.4), lineWidth: 1))
    }

    // MARK: input

    private var inputWell: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("PASTE A LINK OR A VIDEO FILE").font(Signal.mono(10, weight: .semibold)).foregroundStyle(Signal.subtle)
            HStack(spacing: Signal.Space.xs) {
                Image(systemName: "link").font(.system(size: 12)).foregroundStyle(Signal.subtle)
                TextField("", text: $store.draft,
                          prompt: Text("Article, YouTube link or video file").foregroundColor(Signal.subtle))
                    .textFieldStyle(.plain)
                    .font(Signal.mono(12))
                    .foregroundStyle(Signal.text)
                    .focused($fieldFocused)
                    .onSubmit { if store.canIngest { store.ingest() } }
                if store.draft.isEmpty {
                    SignalIconButton(icon: "doc.on.clipboard", help: "Paste from the clipboard") {
                        if let text = Self.clipboardText() { store.draft = text }
                    }
                } else {
                    SignalIconButton(icon: "xmark.circle.fill", help: "Clear") { store.draft = "" }
                }
            }
            .padding(.leading, 10).padding(.trailing, 4).padding(.vertical, 5)
            .background(RoundedRectangle(cornerRadius: Signal.controlRadius).fill(Signal.well))
            .overlay(RoundedRectangle(cornerRadius: Signal.controlRadius)
                .strokeBorder(fieldFocused ? Signal.accent : Signal.line, lineWidth: 1))
            if !store.draft.isEmpty && !store.canIngest {
                Text("That doesn\u{2019}t look like a link or a video file, or it is already in the queue.")
                    .font(Signal.prose(11)).foregroundStyle(Signal.attention)
            }
        }
    }

    // MARK: jobs

    @ViewBuilder private var jobsSection: some View {
        if store.jobs.isEmpty {
            HStack(spacing: Signal.Space.sm) {
                Image(systemName: "sparkles").foregroundStyle(Signal.subtle)
                Text("Nothing filed yet. Copy a link, open Magpie and press Ingest.")
                    .font(Signal.prose(12)).foregroundStyle(Signal.muted)
            }
            .padding(.vertical, Signal.Space.xs)
        } else {
            VStack(alignment: .leading, spacing: 6) {
                Text("RECENT").font(Signal.mono(10, weight: .semibold)).foregroundStyle(Signal.subtle)
                ScrollView {
                    VStack(spacing: 6) {
                        ForEach(store.jobs.prefix(8)) { job in
                            JobRow(job: job, store: store, openDoctor: { show("doctor") })
                        }
                    }
                }
                .frame(maxHeight: 300)
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    // MARK: footer

    private var footer: some View {
        VStack(spacing: 2) {
            if noKnowledgeBase {
                Text("No knowledge base yet \u{2014} paste a link to start one.")
                    .font(Signal.prose(11)).foregroundStyle(Signal.attention)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Signal.Space.sm).padding(.bottom, 4)
            }
            SignalMenuRow(icon: "books.vertical", title: "Open knowledge base", hint: "\u{2318}K") {
                noKnowledgeBase = !store.openKnowledgeBase()
            }
            .keyboardShortcut("k", modifiers: .command)
            if let terminalError {
                Text(terminalError)
                    .font(Signal.prose(11)).foregroundStyle(Signal.attention)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Signal.Space.sm).padding(.bottom, 4)
            }
            SignalMenuRow(icon: "terminal", title: "Ask in Terminal", hint: "\u{2318}T") { openTerminal() }
                .keyboardShortcut("t", modifiers: .command)
            SignalMenuRow(icon: "stethoscope", title: "Doctor\u{2026}", hint: "\u{2318}D") { show("doctor") }
                .keyboardShortcut("d", modifiers: .command)
            SignalMenuRow(icon: "gearshape", title: "Settings\u{2026}", hint: "\u{2318},") { show("settings") }
                .keyboardShortcut(",", modifiers: .command)
            if RebuildController.shared.canRebuild {
                SignalMenuRow(icon: "arrow.triangle.2.circlepath",
                              title: rebuilding ? "Rebuilding\u{2026}" : "Rebuild & restart",
                              tint: rebuilding ? Signal.attention : Signal.text) {
                    if !rebuilding { RebuildController.shared.rebuildAndRestart() }
                }
                .disabled(rebuilding)
            }
            Rectangle().fill(Signal.line).frame(height: 1).padding(.vertical, 4)
            SignalMenuRow(icon: "power", title: "Quit Magpie", hint: "\u{2318}Q", tint: Signal.danger) {
                NSApplication.shared.terminate(nil)
            }
            .keyboardShortcut("q", modifiers: .command)
        }
        .padding(Signal.Space.sm)
        .background(Signal.surface)
    }

    private func openTerminal() {
        terminalError = nil
        let command = AppContext.command
        Task.detached {
            let error = command.openTerminal()
            await MainActor.run { terminalError = error }
        }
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
    @State private var hovered = false

    private var opensNote: Bool {
        if case .succeeded = job.state { return store.canOpenNote(job) }
        return false
    }

    var body: some View {
        HStack(alignment: .top, spacing: Signal.Space.sm) {
            Image(systemName: job.inputKind == .file ? "film" : "link")
                .font(.system(size: 11))
                .foregroundStyle(Signal.subtle)
                .frame(width: 16, height: 16)
            VStack(alignment: .leading, spacing: 3) {
                Text(job.title ?? job.input)
                    .font(Signal.prose(12, weight: .medium))
                    .foregroundStyle(Signal.text)
                    .lineLimit(1).truncationMode(.middle)
                HStack(spacing: 5) {
                    Circle().fill(tint).frame(width: 6, height: 6)
                    statusLine
                }
            }
            Spacer(minLength: Signal.Space.xs)
            actions
        }
        .padding(Signal.Space.sm)
        .background(RoundedRectangle(cornerRadius: Signal.controlRadius)
            .fill(store.highlightedJobID == job.id ? Signal.accent.opacity(0.14) : (hovered && opensNote ? Signal.raised : Signal.surface)))
        .overlay(RoundedRectangle(cornerRadius: Signal.controlRadius)
            .strokeBorder(store.highlightedJobID == job.id ? Signal.accent : Signal.line.opacity(0.6), lineWidth: 1))
        .contentShape(Rectangle())
        .onHover { hovered = $0 }
        .onTapGesture { if opensNote { store.openNote(job) } }
        .help(opensNote ? "Open the note" : job.input)
    }

    private var tint: Color {
        switch job.state {
        case .queued: return Signal.subtle
        case .running: return Signal.attention
        case .succeeded: return Signal.accent
        case .cancelled: return Signal.control
        case .failed: return Signal.danger
        }
    }

    @ViewBuilder private var actions: some View {
        switch job.state {
        case .queued, .running:
            SignalIconButton(icon: "xmark", help: "Cancel", tint: Signal.muted) { store.cancel(job) }
        case .succeeded:
            HStack(spacing: 4) {
                if store.canOpenNote(job) {
                    Button("Open") { store.openNote(job) }.buttonStyle(SignalButton(variant: .secondary, size: 11))
                }
                removeButton
            }
        case .failed:
            HStack(spacing: 4) {
                Button("Doctor") { openDoctor() }.buttonStyle(SignalButton(variant: .danger, size: 11))
                removeButton
            }
        case .cancelled:
            removeButton
        }
    }

    private var removeButton: some View {
        SignalIconButton(icon: "xmark", help: "Remove from Recent (the note stays)", tint: Signal.muted) {
            store.remove(job)
        }
    }

    @ViewBuilder private var statusLine: some View {
        switch job.state {
        case .queued:
            caption("Waiting")
        case .running:
            TimelineView(.periodic(from: .now, by: 1)) { context in
                let seconds = Int(context.date.timeIntervalSince(job.startedAt ?? job.createdAt))
                caption("\(stageText(job.latestStage)) \u{00B7} \(formatElapsed(seconds))").monospacedDigit()
            }
        case .succeeded:
            caption(store.canOpenNote(job) ? "Done" : "Done \u{00B7} note not found")
        case .cancelled:
            caption("Cancelled")
        case .failed(let reason):
            caption(reason.plainText)
        }
    }

    private func caption(_ text: String) -> Text {
        Text(text).font(Signal.prose(11)).foregroundColor(Signal.muted)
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
