import Foundation

public protocol NoteOpening {
    func open(path: String)
    /// Opens the note and calls `done` once the system has handed it to an app
    /// (or failed to). The default calls `open(path:)` and finishes at once.
    func open(path: String, done: @escaping () -> Void)
}

extension NoteOpening {
    public func open(path: String, done: @escaping () -> Void) {
        open(path: path)
        done()
    }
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
    /// The row to flash when the same link is pasted twice.
    @Published public private(set) var highlightedJobID: UUID?
    /// Rows whose note is being opened right now: their Open button waits, and a second click does nothing.
    @Published public private(set) var openingJobIDs: Set<UUID> = []
    @Published public private(set) var settings = MagpieSettings()
    /// Every knowledge base and the current one, from `magpie kb list --json`.
    @Published public private(set) var bases = KnowledgeBaseList.fallback()
    @Published public var draft: String = ""
    @Published public private(set) var prefilled = false

    private let launcher: PipelineLaunching
    private let history: JobHistory
    private let opener: NoteOpening
    private let notifier: Notifier
    private let fileExists: (String) -> Bool
    private let now: () -> Date
    private var queue: JobQueue
    private var handles: [UUID: PipelineHandle] = [:]
    private var prefilledJobs: Set<UUID> = []
    private var shuttingDown = false
    private var panelIsShown = false

    public init(
        launcher: PipelineLaunching,
        history: JobHistory,
        opener: NoteOpening,
        notifier: Notifier = SilentNotifier(),
        maxParallel: Int = 1,
        fileExists: @escaping (String) -> Bool = { FileManager.default.fileExists(atPath: $0) },
        now: @escaping () -> Date = Date.init
    ) {
        self.launcher = launcher
        self.history = history
        self.opener = opener
        self.notifier = notifier
        self.fileExists = fileExists
        self.now = now
        let loaded = history.load()
        self.jobs = loaded
        self.queue = JobQueue(jobs: loaded, maxParallel: maxParallel)
    }

    // MARK: settings

    /// New settings from the pipeline's settings command: a new `max_parallel` applies to the
    /// next scheduling decision, which is now.
    public func applySettings(_ new: MagpieSettings) {
        settings = new
        queue.openWhenDone = new.openWhenDone
        run(queue.setMaxParallel(new.maxParallel, now: now()))
        sync()
    }

    /// A fresh `magpie kb list --json` answer: the panel's picker and the next queued job follow it.
    public func applyBases(_ new: KnowledgeBaseList) {
        bases = new
    }

    /// The knowledge-base name a job row shows, only when more than one base is listed.
    public func baseCaption(for job: Job) -> String? {
        guard bases.count > 1 else { return nil }
        return bases.name(for: job.kbId)
    }

    public var runningCount: Int { jobs.filter { $0.state == .running }.count }
    public var queuedCount: Int { jobs.filter { $0.state == .queued }.count }

    /// The jobs the popover lists, at most `limit`: every running job first,
    /// then the rest newest first. Jobs are stored newest first, so without
    /// this a burst of newer waiting links pushed the running ones past the
    /// cut while the header still counted them as running.
    public func listedJobs(limit: Int = 8) -> [Job] {
        Self.listed(jobs, limit: limit)
    }

    nonisolated public static func listed(_ jobs: [Job], limit: Int) -> [Job] {
        let running = jobs.filter { $0.state == .running }
        let rest = jobs.filter { $0.state != .running }
        return Array((running + rest).prefix(max(limit, running.count)))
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
        let depth = queue.activeCount + 1
        let base = bases.currentBase
        // Before a real `kb list` answer the current base is unknown: name none, so the
        // pipeline files into whatever is current when the job runs.
        let outcome = queue.enqueue(input: input, kind: kind, kbId: bases.loaded ? base.id : nil, now: now())
        draft = ""
        let guess = kind == .file ? "file" : (Self.looksLikeVideo(input) ? "video" : "article")
        Analytics.track("job_queued", [
            "kind_guess": .string(guess),
            "queue_depth": .int(outcome.duplicate ? queue.activeCount : depth),
            "duplicate": .bool(outcome.duplicate),
            "base_builtin": .bool(bases.loaded ? base.builtin : true),
        ])
        if outcome.duplicate {
            highlightedJobID = outcome.duplicateOf
            prefilled = false
            return
        }
        highlightedJobID = nil
        if let job = outcome.job, prefilled { prefilledJobs.insert(job.id) }
        prefilled = false
        run(outcome.effects)
        sync()
        history.save(jobs)
    }

    /// A link from outside the popover (the inbox, `magpie enqueue`): the same checks, queue,
    /// duplicate rule, analytics and effects as `ingest()`, but links only (a file path from
    /// another process is refused) and the draft, prefill and highlight are left alone.
    /// True when the link is in the queue (newly or already, as a duplicate); false when refused.
    @discardableResult
    public func enqueueExternal(_ text: String, source: String, kbId: String? = nil) -> Bool {
        let sourceLabel = Self.analyticsSource(source)
        guard InputClassifier.classify(text, fileExists: { _ in false }) == .link else {
            Analytics.track("inbox_link_received", ["outcome": "refused", "source": .string(sourceLabel)])
            return false
        }
        let input = InputClassifier.normalize(text)
        let depth = queue.activeCount + 1
        // The base the sender named, else the one current as the link arrives (once known),
        // else none: the pipeline's current base when the job runs.
        let base = bases.currentBase
        let stamped = kbId ?? (bases.loaded ? base.id : nil)
        let outcome = queue.enqueue(input: input, kind: .link, kbId: stamped, now: now())
        Analytics.track("job_queued", [
            "kind_guess": .string(Self.looksLikeVideo(input) ? "video" : "article"),
            "queue_depth": .int(outcome.duplicate ? queue.activeCount : depth),
            "duplicate": .bool(outcome.duplicate),
            "base_builtin": .bool(stamped == nil || stamped == KnowledgeBase.builtinID),
        ])
        Analytics.track("inbox_link_received", [
            "outcome": .string(outcome.duplicate ? "duplicate" : "queued"),
            "source": .string(sourceLabel),
        ])
        if outcome.duplicate { return true }
        run(outcome.effects)
        sync()
        history.save(jobs)
        return true
    }

    /// The sender's name for analytics only when it has the inbox's own shape, else "other".
    nonisolated static func analyticsSource(_ source: String) -> String {
        let allowed = Set("abcdefghijklmnopqrstuvwxyz0123456789-")
        guard (1...32).contains(source.count), source.allSatisfy({ allowed.contains($0) }) else { return "other" }
        return source
    }

    private static func looksLikeVideo(_ input: String) -> Bool {
        guard let host = URL(string: input)?.host?.lowercased() else { return false }
        return host.contains("youtube.com") || host == "youtu.be" || host.contains("youtube-nocookie.com")
    }

    /// Cancel one job: a waiting one leaves the line, a running one is stopped with its helpers.
    public func cancel(_ job: Job) {
        run(queue.cancel(id: job.id, now: now()))
        sync()
        history.save(jobs)
    }

    /// Take a finished, failed or cancelled job off the Recent list (the "x" on its row).
    /// The note stays in the knowledge base; only the list entry goes.
    public func remove(_ job: Job) {
        let status: String
        switch job.state {
        case .succeeded: status = "ok"
        case .failed: status = "failed"
        case .cancelled: status = "cancelled"
        default: return
        }
        guard queue.remove(id: job.id) else { return }
        if highlightedJobID == job.id { highlightedJobID = nil }
        sync()
        history.save(jobs)
        Analytics.track("job_removed", ["status": .string(status)])
    }

    public func canOpenNote(_ job: Job) -> Bool {
        if case .succeeded(let path?, _, _) = job.state { return fileExists(path) }
        return false
    }

    public func isOpeningNote(_ job: Job) -> Bool { openingJobIDs.contains(job.id) }

    public func openNote(_ job: Job, trigger: String = "row_click") {
        guard case .succeeded(let path?, _, _) = job.state, fileExists(path),
              !openingJobIDs.contains(job.id) else { return }
        let id = job.id
        openingJobIDs.insert(id)
        Analytics.track("note_opened", ["trigger": .string(trigger)])
        opener.open(path: path) { [weak self] in
            onMain { self?.openingJobIDs.remove(id) }
        }
    }

    /// "Open knowledge base": shows the current knowledge base's folder in Finder when it exists.
    /// False means there is none yet.
    @discardableResult
    public func openKnowledgeBase() -> Bool {
        let base = bases.currentBase
        let path = base.builtin ? settings.kbURL.path : base.url.path
        let existed = fileExists(path)
        Analytics.track("kb_folder_opened", ["existed": .bool(existed)])
        if existed { opener.open(path: path) }
        return existed
    }

    /// Quit: stop every running job and the helpers it started.
    public func shutdown() {
        shuttingDown = true
        for handle in handles.values { handle.terminateForQuit() }
        handles.removeAll()
        history.save(jobs)
    }

    // MARK: running

    private func sync() {
        jobs = queue.jobs
    }

    private func run(_ effects: [QueueEffect]) {
        var pending = effects
        while !pending.isEmpty {
            let effect = pending.removeFirst()
            switch effect {
            case .start(let id):
                pending += launch(id)
            case .terminate(let id):
                handles.removeValue(forKey: id)?.terminate()
            case .notify(let id):
                notify(id)
            case .openNote(let path):
                if fileExists(path) {
                    opener.open(path: path)
                    Analytics.track("note_opened", ["trigger": "auto"])
                }
            }
        }
    }

    private func launch(_ id: UUID) -> [QueueEffect] {
        guard !shuttingDown, let job = queue.jobs.first(where: { $0.id == id }) else { return [] }
        do {
            handles[id] = try launcher.launch(
                input: job.input,
                base: job.kbId,
                onEvent: { [weak self] event in onMain { self?.handle(event, for: id) } },
                onExit: { [weak self] code, signal, _ in onMain { self?.exited(code, signal, for: id) } }
            )
            return []
        } catch {
            let reason: FailureReason = (error as? PipelineError) == .pipelineMissing ? .pipelineMissing : .launchFailed
            let effects = queue.launchFailed(id: id, reason: reason, now: now())
            recordFinish(id)
            return effects
        }
    }

    private func handle(_ event: PipelineEvent, for id: UUID) {
        let effects = queue.apply(event: event, to: id, now: now())
        sync()
        recordFinish(id)
        run(effects)
        sync()
    }

    private func exited(_ code: Int32, _ signal: Bool, for id: UUID) {
        handles.removeValue(forKey: id)
        let effects = queue.processExited(id: id, code: code, signal: signal, now: now())
        sync()
        recordFinish(id)
        run(effects)
        sync()
    }

    private var finishedRecorded: Set<UUID> = []

    /// On the move to a terminal state: count it once and save the history.
    private func recordFinish(_ id: UUID) {
        guard let job = queue.jobs.first(where: { $0.id == id }), job.state.isTerminal,
              !finishedRecorded.contains(id) else { return }
        finishedRecorded.insert(id)
        let started = job.startedAt ?? job.createdAt
        let end = job.finishedAt ?? now()
        let duration = Int(max(0, end.timeIntervalSince(started)) * 1000)
        let waited = Int(max(0, started.timeIntervalSince(job.createdAt)) * 1000)
        var status = "cancelled"
        var reason = "none"
        switch job.state {
        case .succeeded: status = "ok"
        case .failed(let r): status = "failed"; reason = r.code
        default: break
        }
        let kind = job.analyticsKind == "other" ? (Self.looksLikeVideo(job.input) || job.inputKind == .file ? "video" : "article") : job.analyticsKind
        Analytics.track("job_finished", [
            "status": .string(status),
            "kind": .string(kind),
            "duration_ms": .int(duration),
            "waited_ms": .int(waited),
            "reason": .string(reason),
        ])
        history.save(queue.jobs)
    }

    private func notify(_ id: UUID) {
        guard let job = queue.jobs.first(where: { $0.id == id }) else { return }
        switch job.state {
        case .succeeded(let path, _, _):
            notifier.post(title: "Filed: \(job.title ?? "a new note")", body: "Click to open the note.", notePath: path)
        case .failed(let reason):
            notifier.post(title: "Couldn't file this link", body: failureText(reason.code), notePath: nil)
        default:
            break
        }
    }
}
