import Foundation

public protocol NoteOpening {
    func open(path: String)
}

private func onMain(_ work: @escaping @MainActor () -> Void) {
    if Thread.isMainThread {
        MainActor.assumeIsolated { work() }
    } else {
        DispatchQueue.main.async { MainActor.assumeIsolated { work() } }
    }
}

/// The screen's seam: everything the panel shows and does, with no AppKit.
@MainActor
public final class JobsStore: ObservableObject {
    @Published public var jobs: [Job]
    @Published public var draft: String = ""
    @Published public private(set) var prefilled = false

    private let launcher: PipelineLaunching
    private let history: JobHistory
    private let opener: NoteOpening
    private let fileExists: (String) -> Bool
    private let now: () -> Date
    private var activeJobID: UUID?
    private var handle: PipelineHandle?
    private var startedAt: [UUID: Date] = [:]
    private var prefilledJobs: Set<UUID> = []
    private var shuttingDown = false
    private var panelIsShown = false

    public init(
        launcher: PipelineLaunching,
        history: JobHistory,
        opener: NoteOpening,
        fileExists: @escaping (String) -> Bool = { FileManager.default.fileExists(atPath: $0) },
        now: @escaping () -> Date = Date.init
    ) {
        self.launcher = launcher
        self.history = history
        self.opener = opener
        self.fileExists = fileExists
        self.now = now
        self.jobs = history.load()
    }

    public var canIngest: Bool {
        InputClassifier.classify(draft, fileExists: fileExists) != nil
    }

    @discardableResult
    public func prefill(from clipboard: String?) -> Bool {
        guard draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              let text = clipboard, InputClassifier.classify(text, fileExists: fileExists) != nil else {
            prefilled = false
            return false
        }
        let input = InputClassifier.normalize(text)
        // The clipboard still holds what was just sent: offering it again on every open
        // invites a duplicate ingest. A failed job's input is offered, so a retry is one key.
        let alreadySent = jobs.contains { job in
            guard job.input == input else { return false }
            if case .failed = job.state { return false }
            return true
        }
        guard !alreadySent else {
            prefilled = false
            return false
        }
        draft = input
        prefilled = true
        return true
    }

    /// The panel was shown: prefill from the clipboard and record the open, once per show.
    /// Safe to call from several "shown" signals; `panelHidden()` re-arms it.
    public func panelShown(clipboard: () -> String?) {
        guard !panelIsShown else { return }
        panelIsShown = true
        prefill(from: clipboard())
        Analytics.track("menubar_opened", ["prefilled": .bool(prefilled)])
    }

    public func panelHidden() {
        panelIsShown = false
    }

    public func ingest() {
        guard let kind = InputClassifier.classify(draft, fileExists: fileExists) else { return }
        let input = InputClassifier.normalize(draft)
        let job = Job(input: input, inputKind: kind, createdAt: now())
        let ahead = jobs.filter { $0.state == .queued || $0.state == .running }.count
        jobs.insert(job, at: 0)
        draft = ""
        if prefilled { prefilledJobs.insert(job.id) }
        Analytics.track("menubar_ingest_started", [
            "input_kind": .string(kind.rawValue),
            "prefilled": .bool(prefilled),
            "queued_behind": .int(ahead),
        ])
        prefilled = false
        history.save(jobs)
        startNextIfIdle()
    }

    public func canOpenNote(_ job: Job) -> Bool {
        if case .succeeded(let path?, _, _) = job.state { return fileExists(path) }
        return false
    }

    public func openNote(_ job: Job) {
        guard case .succeeded(let path?, _, _) = job.state, fileExists(path) else { return }
        opener.open(path: path)
        Analytics.track("menubar_note_opened", ["kind": .string(job.analyticsKind)])
    }

    public func shutdown() {
        shuttingDown = true
        handle?.terminate()
        history.save(jobs)
    }

    // MARK: running

    private func startNextIfIdle() {
        guard activeJobID == nil, !shuttingDown,
              let index = jobs.lastIndex(where: { $0.state == .queued }) else { return }
        let id = jobs[index].id
        let input = jobs[index].input
        jobs[index].state = .running
        activeJobID = id
        startedAt[id] = now()
        do {
            handle = try launcher.launch(
                input: input,
                onEvent: { [weak self] event in onMain { self?.handle(event, for: id) } },
                onExit: { [weak self] code, signal, _ in onMain { self?.exited(code, signal, for: id) } }
            )
        } catch {
            let reason: FailureReason = (error as? PipelineError) == .pipelineMissing ? .pipelineMissing : .launchFailed
            apply(id) { job in
                var j = job
                j.state = .failed(reason: reason)
                j.finishedAt = self.now()
                return j
            }
            activeJobID = nil
            handle = nil
            startNextIfIdle()
        }
    }

    private func handle(_ event: PipelineEvent, for id: UUID) {
        apply(id) { $0.applying(event, now: self.now()) }
    }

    private func exited(_ code: Int32, _ signal: Bool, for id: UUID) {
        apply(id) { $0.finishing(exitCode: code, terminatedBySignal: signal, now: self.now()) }
        if activeJobID == id {
            activeJobID = nil
            handle = nil
        }
        startNextIfIdle()
    }

    /// Fold a change into one job; on the move to a terminal state, record it and save.
    private func apply(_ id: UUID, _ change: (Job) -> Job) {
        guard let index = jobs.firstIndex(where: { $0.id == id }) else { return }
        let before = jobs[index]
        let after = change(before)
        guard after != before else { return }
        jobs[index] = after
        guard !before.state.isTerminal, after.state.isTerminal else { return }
        let started = startedAt[id] ?? after.createdAt
        let duration = Int(max(0, (after.finishedAt ?? now()).timeIntervalSince(started)) * 1000)
        switch after.state {
        case .succeeded(_, _, let warnings):
            Analytics.track("menubar_ingest_finished", [
                "kind": .string(after.analyticsKind),
                "duration_ms": .int(duration),
                "warnings_count": .int(warnings.count),
            ])
        case .failed(let reason):
            Analytics.track("menubar_ingest_failed", [
                "reason": .string(reason.code),
                "duration_ms": .int(duration),
            ])
        default:
            break
        }
        history.save(jobs)
    }
}
