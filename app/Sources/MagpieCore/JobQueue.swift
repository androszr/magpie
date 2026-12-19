import Foundation

public enum QueueEffect: Equatable {
    case start(UUID)
    case terminate(UUID)
    case notify(UUID)
    case openNote(String)
}

public struct EnqueueOutcome {
    public var job: Job?
    /// The input is already queued or running: nothing was added.
    public var duplicate: Bool
    public var duplicateOf: UUID?
    public var effects: [QueueEffect]
}

/// The scheduler: pure, no processes, no clock of its own. Every call returns what the
/// caller should now do. Jobs are kept newest first; the oldest queued job starts next.
public struct JobQueue {
    public static let keepFinished = 20
    public static let parallelRange = 1...4

    public private(set) var jobs: [Job]
    public private(set) var maxParallel: Int
    public var openWhenDone: Bool
    /// Jobs whose process is started and has not exited (a job's result line can come first).
    private var live: Set<UUID> = []

    public init(jobs: [Job] = [], maxParallel: Int = 2, openWhenDone: Bool = false) {
        self.jobs = jobs
        self.maxParallel = min(Self.parallelRange.upperBound, max(Self.parallelRange.lowerBound, maxParallel))
        self.openWhenDone = openWhenDone
    }

    public var runningCount: Int { jobs.filter { $0.state == .running }.count }
    public var queuedCount: Int { jobs.filter { $0.state == .queued }.count }
    public var activeCount: Int { jobs.filter { $0.state == .queued || $0.state == .running }.count }

    /// Replace the list wholesale (a history load, a test setup).
    public mutating func replaceJobs(_ new: [Job]) { jobs = new }

    /// A duplicate is the same input going into the same knowledge base while it waits or runs.
    public mutating func enqueue(input: String, kind: InputKind, kbId: String? = nil, now: Date) -> EnqueueOutcome {
        if let same = jobs.first(where: { $0.input == input && $0.kbId == kbId && ($0.state == .queued || $0.state == .running) }) {
            return EnqueueOutcome(job: nil, duplicate: true, duplicateOf: same.id, effects: [])
        }
        let job = Job(input: input, inputKind: kind, createdAt: now, kbId: kbId)
        jobs.insert(job, at: 0)
        let effects = fill(now: now)
        trim()
        return EnqueueOutcome(job: job, duplicate: false, duplicateOf: nil, effects: effects)
    }

    public mutating func apply(event: PipelineEvent, to id: UUID, now: Date) -> [QueueEffect] {
        guard let i = jobs.firstIndex(where: { $0.id == id }) else { return [] }
        let before = jobs[i]
        guard !before.state.isTerminal else { return [] }
        jobs[i] = before.applying(event, now: now)
        let effects = transitionEffects(before: before, after: jobs[i])
        trim()
        return effects
    }

    public mutating func processExited(id: UUID, code: Int32, signal: Bool, now: Date) -> [QueueEffect] {
        live.remove(id)
        var effects: [QueueEffect] = []
        if let i = jobs.firstIndex(where: { $0.id == id }) {
            let before = jobs[i]
            if !before.state.isTerminal {
                jobs[i] = before.finishing(exitCode: code, terminatedBySignal: signal, now: now)
                effects += transitionEffects(before: before, after: jobs[i])
            }
        }
        effects += fill(now: now)
        trim()
        return effects
    }

    /// The process could not be started at all.
    public mutating func launchFailed(id: UUID, reason: FailureReason, now: Date) -> [QueueEffect] {
        live.remove(id)
        var effects: [QueueEffect] = []
        if let i = jobs.firstIndex(where: { $0.id == id }), !jobs[i].state.isTerminal {
            let before = jobs[i]
            jobs[i].state = .failed(reason: reason)
            jobs[i].finishedAt = now
            effects += transitionEffects(before: before, after: jobs[i])
        }
        effects += fill(now: now)
        trim()
        return effects
    }

    public mutating func cancel(id: UUID, now: Date) -> [QueueEffect] {
        guard let i = jobs.firstIndex(where: { $0.id == id }) else { return [] }
        switch jobs[i].state {
        case .queued:
            jobs.remove(at: i)
            return []
        case .running:
            jobs[i].state = .cancelled
            jobs[i].finishedAt = now
            live.remove(id)
            return [.terminate(id)] + fill(now: now)
        default:
            return []
        }
    }

    /// Take a finished, failed or cancelled job off the list. A waiting or running job is
    /// left alone: that is `cancel`. The note itself is never touched. True when removed.
    @discardableResult
    public mutating func remove(id: UUID) -> Bool {
        guard let i = jobs.firstIndex(where: { $0.id == id }), jobs[i].state.isTerminal else { return false }
        jobs.remove(at: i)
        return true
    }

    public mutating func setMaxParallel(_ n: Int, now: Date) -> [QueueEffect] {
        maxParallel = min(Self.parallelRange.upperBound, max(Self.parallelRange.lowerBound, n))
        return fill(now: now)
    }

    /// Every id whose process is still alive, for the quit-time cancel.
    public var liveIDs: [UUID] { Array(live) }

    // MARK: private

    private mutating func fill(now: Date) -> [QueueEffect] {
        var effects: [QueueEffect] = []
        while live.count < maxParallel, let i = jobs.lastIndex(where: { $0.state == .queued }) {
            jobs[i].state = .running
            jobs[i].startedAt = now
            live.insert(jobs[i].id)
            effects.append(.start(jobs[i].id))
        }
        return effects
    }

    private func transitionEffects(before: Job, after: Job) -> [QueueEffect] {
        guard !before.state.isTerminal, after.state.isTerminal else { return [] }
        switch after.state {
        case .succeeded(let path, _, _):
            var effects: [QueueEffect] = [.notify(after.id)]
            if openWhenDone, let path = path { effects.append(.openNote(path)) }
            return effects
        case .failed:
            return [.notify(after.id)]
        default:
            return []
        }
    }

    /// Finished jobs beyond the 20 newest are dropped from the list.
    private mutating func trim() {
        var seen = 0
        jobs = jobs.filter { job in
            guard job.state.isTerminal else { return true }
            seen += 1
            return seen <= Self.keepFinished
        }
    }
}
