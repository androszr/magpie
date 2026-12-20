import AppKit
import MagpieCore
import SwiftUI

/// The menu-bar panel. On macOS 26 and later it is Liquid Glass tinted with Magpie's
/// green; on older systems the same layout sits on the opaque Signal canvas.
struct PopoverView: View {
    @ObservedObject var store: JobsStore
    @Environment(\.openWindow) private var openWindow
    @State private var noKnowledgeBase = false
    @State private var terminalError: String?
    @State private var baseError: String?
    @State private var rebuilding = RebuildController.shared.isBuilding
    @State private var dropTargeted = false
    @State private var contentHeight: CGFloat = 0
    @FocusState private var fieldFocused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: Signal.Space.md) {
            header
            dropZone
            jobsSection
            footer
        }
        .padding(Signal.Space.lg)
        .frame(width: 380)
        .background(Signal.glassSmoke)
        .magpieGlass(in: Rectangle(), tint: Signal.glassTint, fallback: Signal.canvas)
        .environment(\.colorScheme, .dark)
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
        .background(WindowHeightFitter(height: contentHeight))
        .background(WindowVisibility(
            onShown: {
                store.panelShown(clipboard: { Self.clipboardText() }); fieldFocused = true
                BaseActions.reload(store, AppContext.command)
            },
            onHidden: { store.panelHidden() }
        ))
        .onAppear {
            // Hands the Library window's door to the note opener: Open shows the note there.
            LibraryWindowDoor.openWindow = openWindow
            store.panelShown(clipboard: { Self.clipboardText() }); fieldFocused = true
        }
        .onReceive(NotificationCenter.default.publisher(for: RebuildController.changed)) { _ in
            rebuilding = RebuildController.shared.isBuilding
        }
    }

    // MARK: header

    private var header: some View {
        HStack(spacing: Signal.Space.sm) {
            Image(systemName: "bird.fill")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(Signal.accent)
            Text("Magpie").font(Signal.prose(16, weight: .bold)).foregroundStyle(Signal.text)
            baseMenu
            Spacer()
            statusPill
        }
    }

    /// Which knowledge base new links go into, and the switch between them.
    private var baseMenu: some View {
        Menu {
            ForEach(store.bases.bases) { base in
                Button {
                    baseError = nil
                    BaseActions.use(base.id, surface: "popover", store: store, command: AppContext.command) {
                        baseError = "Could not switch the knowledge base: \($0)"
                    }
                } label: {
                    if base.id == store.bases.current {
                        Label(base.name, systemImage: "checkmark")
                    } else {
                        Text(base.name)
                    }
                }
            }
            Divider()
            Button("Manage\u{2026}") { show("settings") }
        } label: {
            HStack(spacing: 4) {
                Image(systemName: "tray.full").font(.system(size: 10, weight: .semibold))
                Text(store.bases.currentBase.name)
                    .font(Signal.prose(11, weight: .semibold))
                    .lineLimit(1).truncationMode(.tail)
                    .frame(maxWidth: 140, alignment: .leading)
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .bold))
            }
            .foregroundStyle(Signal.text)
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(Capsule().fill(Color.white.opacity(0.08)))
            .overlay(Capsule().strokeBorder(Color.white.opacity(0.16), lineWidth: 1))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .help("New links go into this knowledge base")
    }

    private var statusPill: some View {
        let running = store.runningCount, queued = store.queuedCount
        let busy = running + queued > 0
        let words: String = rebuilding ? "rebuilding"
            : busy ? (queued > 0 ? "\(running) running \u{00B7} \(queued) waiting" : "\(running) running")
            : "idle"
        let tint = rebuilding ? Signal.attention : (busy ? Signal.accent : Signal.muted)
        return HStack(spacing: 5) {
            Circle().fill(tint).frame(width: 6, height: 6)
            Text(words).font(Signal.prose(11, weight: .medium)).foregroundStyle(tint)
        }
        .padding(.horizontal, 9).padding(.vertical, 4)
        .background(Capsule().fill(tint.opacity(0.14)))
        .overlay(Capsule().strokeBorder(tint.opacity(0.35), lineWidth: 1))
    }

    // MARK: drop zone: paste, type or drop

    private var dropZone: some View {
        VStack(spacing: Signal.Space.sm) {
            HStack(spacing: 6) {
                Image(systemName: dropTargeted ? "tray.and.arrow.down.fill" : "arrow.down.to.line")
                    .font(.system(size: 13, weight: .semibold))
                Text(dropTargeted ? "Drop to add it" : "Drop a video, or paste a link")
                    .font(Signal.prose(13, weight: .semibold))
            }
            .foregroundStyle(dropTargeted ? Signal.accent : Signal.text)
            HStack(spacing: Signal.Space.xs) {
                Image(systemName: "link").font(.system(size: 12)).foregroundStyle(Signal.muted)
                TextField("", text: $store.draft,
                          prompt: Text("Article, YouTube link or video file").foregroundColor(Signal.subtle))
                    .textFieldStyle(.plain)
                    .font(Signal.prose(12))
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
            .padding(.leading, 12).padding(.trailing, 4).padding(.vertical, 5)
            .background(Capsule().fill(Signal.glassWell))
            .overlay(Capsule().strokeBorder(fieldFocused ? Signal.accent.opacity(0.8) : Color.white.opacity(0.12), lineWidth: 1))
            if !store.draft.isEmpty && !store.canIngest {
                Text("That doesn\u{2019}t look like a link or a video file, or it is already in the queue.")
                    .font(Signal.prose(11)).foregroundStyle(Signal.attention)
                    .multilineTextAlignment(.center)
            }
            ingestButton
        }
        .padding(Signal.Space.md)
        .frame(maxWidth: .infinity)
        .background(RoundedRectangle(cornerRadius: 18).fill(Color.white.opacity(dropTargeted ? 0.12 : 0.05)))
        .overlay(RoundedRectangle(cornerRadius: 18)
            .strokeBorder(dropTargeted ? Signal.accent : Signal.accent.opacity(0.45),
                          style: StrokeStyle(lineWidth: 1.5, dash: [5, 4])))
        .dropDestination(for: URL.self) { urls, _ in
            guard let url = urls.first else { return false }
            store.draft = url.isFileURL ? url.path : url.absoluteString
            Analytics.track("input_dropped", ["kind": .string(url.isFileURL ? "file" : "link")])
            return true
        } isTargeted: { dropTargeted = $0 }
    }

    @ViewBuilder private var ingestButton: some View {
        let label = HStack(spacing: 6) {
            Text("Ingest")
            Text("\u{21A9}").font(Signal.mono(11)).opacity(0.6)
        }
        if #available(macOS 26, *) {
            Button { store.ingest() } label: {
                label.font(Signal.prose(13, weight: .bold)).foregroundStyle(Signal.accentInk).padding(.horizontal, 12)
            }
            .buttonStyle(.glassProminent)
            .tint(Signal.accent)
            .controlSize(.large)
            .disabled(!store.canIngest)
            .keyboardShortcut(.defaultAction)
        } else {
            Button { store.ingest() } label: { label }
                .buttonStyle(SignalButton(variant: .primary, size: 13))
                .disabled(!store.canIngest)
                .keyboardShortcut(.defaultAction)
        }
    }

    // MARK: jobs

    @ViewBuilder private var jobsSection: some View {
        if store.jobs.isEmpty {
            HStack(spacing: Signal.Space.sm) {
                Image(systemName: "sparkles").foregroundStyle(Signal.muted)
                Text("Nothing filed yet. Copy a link, open Magpie and press Ingest.")
                    .font(Signal.prose(12)).foregroundStyle(Signal.muted)
            }
        } else {
            ScrollView {
                VStack(spacing: 4) {
                    ForEach(store.listedJobs(limit: 8)) { job in
                        if job.state == .running {
                            StageCard(job: job, store: store)
                        } else {
                            JobRow(job: job, store: store, openDoctor: { show("doctor") })
                        }
                    }
                }
            }
            .frame(maxHeight: 320)
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: footer

    private var footer: some View {
        VStack(alignment: .leading, spacing: 6) {
            if noKnowledgeBase {
                Text("No knowledge base yet \u{2014} paste a link to start one.")
                    .font(Signal.prose(11)).foregroundStyle(Signal.attention)
            }
            if let terminalError {
                Text(terminalError).font(Signal.prose(11)).foregroundStyle(Signal.attention)
            }
            if let baseError {
                Text(baseError).font(Signal.prose(11)).foregroundStyle(Signal.attention)
            }
            Rectangle().fill(Color.white.opacity(0.12)).frame(height: 1)
            HStack(spacing: 6) {
                GlassChipButton(icon: "books.vertical", title: nil, help: "Library (\u{2318}L)") { show("library") }
                    .keyboardShortcut("l", modifiers: .command)
                GlassChipButton(icon: "folder", title: nil, help: "Open knowledge base (\u{2318}K)") {
                    noKnowledgeBase = !store.openKnowledgeBase()
                }
                .keyboardShortcut("k", modifiers: .command)
                GlassChipButton(icon: "terminal", title: nil, help: "Terminal (\u{2318}T)") { openTerminal() }
                    .keyboardShortcut("t", modifiers: .command)
                GlassChipButton(icon: "stethoscope", title: nil, help: "Doctor (\u{2318}D)") { show("doctor") }
                    .keyboardShortcut("d", modifiers: .command)
                GlassChipButton(icon: "gearshape", title: nil, help: "Settings (\u{2318},)") { show("settings") }
                    .keyboardShortcut(",", modifiers: .command)
                Spacer(minLength: 0)
                if RebuildController.shared.canRebuild {
                    GlassChipButton(icon: "arrow.triangle.2.circlepath", title: nil,
                                    help: rebuilding ? "Rebuilding\u{2026}" : "Rebuild & restart",
                                    tint: rebuilding ? Signal.attention : Signal.text) {
                        if !rebuilding { RebuildController.shared.rebuildAndRestart() }
                    }
                    .disabled(rebuilding)
                }
                GlassChipButton(icon: "power", title: nil, help: "Quit Magpie (\u{2318}Q)", tint: Signal.danger) {
                    NSApplication.shared.terminate(nil)
                }
                .keyboardShortcut("q", modifiers: .command)
            }
        }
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

/// A running job: its title, the time so far, and the pipeline's steps with the
/// current one lit. Sits in a darker well on the glass, never glass of its own.
private struct StageCard: View {
    let job: Job
    @ObservedObject var store: JobsStore

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: Signal.Space.sm) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(job.title ?? job.input)
                        .font(Signal.prose(13, weight: .semibold))
                        .foregroundStyle(Signal.text)
                        .lineLimit(2).truncationMode(.tail)
                        .fixedSize(horizontal: false, vertical: true)
                    if job.title != nil {
                        // The title came first; the link stays beside it, one quiet line.
                        Text(job.input)
                            .font(Signal.prose(11))
                            .foregroundStyle(Signal.muted)
                            .lineLimit(1).truncationMode(.middle)
                    }
                    if let base = store.baseCaption(for: job) {
                        Text(base).font(Signal.prose(10, weight: .medium)).foregroundStyle(Signal.subtle).lineLimit(1)
                    }
                }
                Spacer(minLength: Signal.Space.xs)
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    let seconds = Int(context.date.timeIntervalSince(job.startedAt ?? job.createdAt))
                    Text(formatElapsed(seconds)).font(Signal.prose(12)).monospacedDigit().foregroundStyle(Signal.muted)
                }
                SignalIconButton(icon: "xmark", help: "Cancel", tint: Signal.muted) { store.cancel(job) }
            }
            HStack(alignment: .top, spacing: 4) {
                ForEach(Array(job.steps.enumerated()), id: \.offset) { _, step in
                    VStack(alignment: .leading, spacing: 5) {
                        Capsule().fill(barColor(step.status)).frame(height: 5)
                        Text(step.label)
                            .font(Signal.prose(10, weight: step.status == .current ? .bold : .regular))
                            .foregroundStyle(labelColor(step.status))
                            .lineLimit(1).minimumScaleFactor(0.8)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Text(stageText(job.latestStage)).font(Signal.prose(11)).foregroundStyle(Signal.muted)
        }
        .padding(Signal.Space.md)
        .background(RoundedRectangle(cornerRadius: 16).fill(Signal.glassWell))
        .overlay(RoundedRectangle(cornerRadius: 16)
            .strokeBorder(store.highlightedJobID == job.id ? Signal.accent : Color.white.opacity(0.08), lineWidth: 1))
        .help(job.input)
    }

    private func barColor(_ status: StepStatus) -> Color {
        switch status {
        case .done: return Signal.accent
        case .current: return Signal.attention
        case .upcoming: return Color.white.opacity(0.15)
        }
    }

    private func labelColor(_ status: StepStatus) -> Color {
        switch status {
        case .done: return Signal.text
        case .current: return Signal.attention
        case .upcoming: return Signal.muted
        }
    }
}

/// A waiting or finished job: a state dot, the title, one line of status and its action.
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
        HStack(alignment: .center, spacing: 10) {
            Circle().fill(tint).frame(width: 8, height: 8)
            VStack(alignment: .leading, spacing: 2) {
                Text(job.title ?? job.input)
                    .font(Signal.prose(12, weight: .medium))
                    .foregroundStyle(Signal.text)
                    .lineLimit(2).truncationMode(.tail)
                    .fixedSize(horizontal: false, vertical: true)
                statusLine
                if let base = store.baseCaption(for: job) {
                    Text(base).font(Signal.prose(10, weight: .medium)).foregroundStyle(Signal.subtle).lineLimit(1)
                }
            }
            Spacer(minLength: Signal.Space.xs)
            actions
        }
        .padding(.horizontal, Signal.Space.sm).padding(.vertical, 7)
        .background(RoundedRectangle(cornerRadius: 12)
            .fill(store.highlightedJobID == job.id ? Signal.accent.opacity(0.16)
                  : (hovered && opensNote ? Color.white.opacity(0.08) : Color.clear)))
        .overlay(RoundedRectangle(cornerRadius: 12)
            .strokeBorder(store.highlightedJobID == job.id ? Signal.accent : Color.clear, lineWidth: 1))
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
                    let opening = store.isOpeningNote(job)
                    Button(opening ? "Opening\u{2026}" : "Open") { store.openNote(job) }
                        .buttonStyle(SignalButton(variant: .secondary, size: 11))
                        .disabled(opening)
                        .opacity(opening ? 0.5 : 1)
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
            caption(stageText(job.latestStage))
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

/// Keeps the popover's window exactly as tall as its content, top edge fixed under the
/// menu bar. A MenuBarExtra window grows with its content but never shrinks back, so
/// clearing the job list used to leave an empty band above the panel.
private struct WindowHeightFitter: NSViewRepresentable {
    let height: CGFloat

    func makeNSView(context: Context) -> NSView { NSView() }

    func updateNSView(_ nsView: NSView, context: Context) {
        guard height > 0 else { return }
        let height = height.rounded(.up)
        DispatchQueue.main.async {
            guard let window = nsView.window else { return }
            let content = window.contentRect(forFrameRect: window.frame)
            guard abs(content.height - height) > 0.5 else { return }
            let fitted = NSRect(x: content.minX, y: content.maxY - height, width: content.width, height: height)
            window.setFrame(window.frameRect(forContentRect: fitted), display: true)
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
