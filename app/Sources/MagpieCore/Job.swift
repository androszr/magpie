import Foundation

public enum InputKind: String, Codable {
    case link
    case file
}

public enum FailureReason: Equatable {
    case pipeline(String)
    case launchFailed, pipelineMissing, noResult, badUsage, crashed, interrupted, unknown

    public init(code: String) {
        switch code {
        case "launch_failed": self = .launchFailed
        case "pipeline_missing": self = .pipelineMissing
        case "no_result": self = .noResult
        case "bad_usage": self = .badUsage
        case "crashed": self = .crashed
        case "interrupted": self = .interrupted
        case "unknown", "": self = .unknown
        default: self = .pipeline(code)
        }
    }

    public var code: String {
        switch self {
        case .pipeline(let c): return c
        case .launchFailed: return "launch_failed"
        case .pipelineMissing: return "pipeline_missing"
        case .noResult: return "no_result"
        case .badUsage: return "bad_usage"
        case .crashed: return "crashed"
        case .interrupted: return "interrupted"
        case .unknown: return "unknown"
        }
    }

    /// The one line the row shows.
    public var plainText: String {
        switch self {
        case .launchFailed: return "Failed: Magpie could not start its reading command"
        case .pipelineMissing: return "Failed: the reading command was not found"
        case .noResult: return "Failed: it stopped without an answer"
        case .badUsage: return "Failed: the reading command did not accept this input"
        case .crashed: return "Failed: the reading command crashed"
        case .interrupted: return "Interrupted: Magpie was closed while this was running"
        case .unknown: return "Failed (unknown)"
        case .pipeline(let code):
            switch code {
            case "not_implemented": return "Failed: this kind of link is not supported yet"
            case "unsupported_input": return "Failed: Magpie cannot read this kind of input"
            case "not_found": return "Failed: nothing was found there"
            case "bad_url": return "Failed: this is not a plain web link"
            case "blocked_address": return "Failed: that link points inside this Mac or its network"
            case "http_error": return "Failed: the website answered with an error"
            case "too_large": return "Failed: the page is too large to read"
            case "unsupported_content": return "Failed: the link is not a web page"
            case "unsupported_video_format": return "Failed: this file is not a plain video, so Magpie did not open it"
            case "no_text": return "Failed: the page has too little text to read"
            case "tool_missing": return "Failed: a free tool is missing (run bin/magpie doctor)"
            case "fetch_failed": return "Failed: the page could not be fetched"
            case "extract_failed": return "Failed: the text could not be read from the page"
            case "download_refused": return "Failed: YouTube refused the video, so nothing was filed"
            case "download_rate_limited": return "Failed: YouTube said too many requests, so nothing was filed; try again later"
            case "not_a_youtube_video": return "Failed: this link is not one YouTube video"
            case "nothing_to_read": return "Failed: the video was refused, so nothing was filed"
            case "transcribe_failed": return "Failed: the voice could not be transcribed"
            case "transcribe_model_not_local": return "Failed: the transcription setting names an online engine; pick a local model"
            case "frames_failed": return "Failed: the key frames could not be cut from the video"
            case "claude_failed": return "Failed: Claude could not read it"
            case "claude_limit": return "Failed: Claude usage limit reached \u{2014} retry after it resets"
            case "invalid_claude_output": return "Failed: Claude's answer could not be read"
            case "kb_write_failed": return "Failed: the note could not be saved"
            case "baseline_exists": return "Failed: the Where we are today page already exists (it is only replaced when you ask)"
            case "baseline_invalid": return "Failed: Claude's picture of where we are today could not be checked"
            case "baseline_needs_video": return "Failed: the baseline needs a video file on this Mac"
            case "internal": return "Failed: something went wrong inside Magpie"
            case "cancelled": return "Cancelled"
            case "unknown_base": return "Failed: that knowledge base is no longer listed"
            default: return "Failed (\(code))"
            }
        }
    }
}

public enum JobState: Equatable {
    case queued
    case running
    case succeeded(notePath: String?, kind: String, warnings: [String])
    case failed(reason: FailureReason)
    case cancelled

    public var isTerminal: Bool {
        switch self {
        case .succeeded, .failed, .cancelled: return true
        case .queued, .running: return false
        }
    }
}

extension JobState: Codable {
    private enum Keys: String, CodingKey { case type, notePath, kind, warnings, reason }

    public init(from decoder: Decoder) throws {
        guard let c = try? decoder.container(keyedBy: Keys.self) else { self = .failed(reason: .unknown); return }
        let type = (try? c.decodeIfPresent(String.self, forKey: .type)) ?? nil
        switch type {
        case "queued": self = .queued
        case "running": self = .running
        case "cancelled": self = .cancelled
        case "succeeded":
            self = .succeeded(
                notePath: ((try? c.decodeIfPresent(String.self, forKey: .notePath)) ?? nil),
                kind: ((try? c.decodeIfPresent(String.self, forKey: .kind)) ?? nil) ?? "other",
                warnings: ((try? c.decodeIfPresent([String].self, forKey: .warnings)) ?? nil) ?? []
            )
        case "failed":
            let code = ((try? c.decodeIfPresent(String.self, forKey: .reason)) ?? nil) ?? "unknown"
            self = .failed(reason: FailureReason(code: code))
        default:
            self = .failed(reason: .unknown)
        }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self)
        switch self {
        case .queued: try c.encode("queued", forKey: .type)
        case .running: try c.encode("running", forKey: .type)
        case .cancelled: try c.encode("cancelled", forKey: .type)
        case .succeeded(let notePath, let kind, let warnings):
            try c.encode("succeeded", forKey: .type)
            try c.encodeIfPresent(notePath, forKey: .notePath)
            try c.encode(kind, forKey: .kind)
            try c.encode(warnings, forKey: .warnings)
        case .failed(let reason):
            try c.encode("failed", forKey: .type)
            try c.encode(reason.code, forKey: .reason)
        }
    }
}

public struct Job: Identifiable, Codable, Equatable {
    public var id: UUID
    public var input: String
    public var inputKind: InputKind
    public var createdAt: Date
    public var startedAt: Date?
    public var finishedAt: Date?
    public var title: String?
    public var latestStage: String?
    public var state: JobState
    /// The knowledge base the job files into, stamped when it was queued. Nil for a job saved
    /// before knowledge bases existed: it runs without `--base`, so on the current one.
    public var kbId: String?

    public init(id: UUID = UUID(), input: String, inputKind: InputKind, createdAt: Date = Date(), state: JobState = .queued,
                kbId: String? = nil) {
        self.id = id
        self.input = input
        self.inputKind = inputKind
        self.createdAt = createdAt
        self.startedAt = nil
        self.finishedAt = nil
        self.title = nil
        self.latestStage = nil
        self.state = state
        self.kbId = kbId
    }

    private enum Keys: String, CodingKey { case id, input, inputKind, createdAt, startedAt, finishedAt, title, latestStage, state, kbId }

    /// Every key is optional on read: an older or newer file never stops the app opening.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = ((try? c.decodeIfPresent(UUID.self, forKey: .id)) ?? nil) ?? UUID()
        input = ((try? c.decodeIfPresent(String.self, forKey: .input)) ?? nil) ?? ""
        inputKind = ((try? c.decodeIfPresent(InputKind.self, forKey: .inputKind)) ?? nil) ?? .link
        createdAt = ((try? c.decodeIfPresent(Date.self, forKey: .createdAt)) ?? nil) ?? .distantPast
        startedAt = (try? c.decodeIfPresent(Date.self, forKey: .startedAt)) ?? nil
        finishedAt = (try? c.decodeIfPresent(Date.self, forKey: .finishedAt)) ?? nil
        title = (try? c.decodeIfPresent(String.self, forKey: .title)) ?? nil
        latestStage = (try? c.decodeIfPresent(String.self, forKey: .latestStage)) ?? nil
        state = ((try? c.decodeIfPresent(JobState.self, forKey: .state)) ?? nil) ?? .failed(reason: .unknown)
        kbId = (try? c.decodeIfPresent(String.self, forKey: .kbId)) ?? nil
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: Keys.self)
        try c.encode(id, forKey: .id)
        try c.encode(input, forKey: .input)
        try c.encode(inputKind, forKey: .inputKind)
        try c.encode(createdAt, forKey: .createdAt)
        try c.encodeIfPresent(startedAt, forKey: .startedAt)
        try c.encodeIfPresent(finishedAt, forKey: .finishedAt)
        try c.encodeIfPresent(title, forKey: .title)
        try c.encodeIfPresent(latestStage, forKey: .latestStage)
        try c.encode(state, forKey: .state)
        try c.encodeIfPresent(kbId, forKey: .kbId)
    }

    // MARK: reducer

    /// The result line is authoritative; events after a terminal state are ignored.
    public func applying(_ event: PipelineEvent, now: Date = Date()) -> Job {
        guard !state.isTerminal else { return self }
        var job = self
        switch event {
        case .progress(let stage, _):
            job.state = .running
            if !stage.isEmpty { job.latestStage = stage }
        case .title(let title):
            job.title = title
        case .result(let result):
            job.finishedAt = now
            if let title = result.title { job.title = title }
            if result.status == "ok" {
                job.state = .succeeded(notePath: result.notePath, kind: result.kind ?? "other", warnings: result.warnings)
            } else if result.error == "cancelled" {
                job.state = .cancelled
            } else {
                job.state = .failed(reason: FailureReason(code: result.error ?? "unknown"))
            }
        case .unknown:
            break
        }
        return job
    }

    /// Reconcile the process exit when no result line arrived.
    public func finishing(exitCode: Int32, terminatedBySignal: Bool, now: Date = Date()) -> Job {
        guard !state.isTerminal else { return self }
        var job = self
        job.finishedAt = now
        if terminatedBySignal {
            job.state = .failed(reason: .crashed)
        } else if exitCode == 2 {
            job.state = .failed(reason: .badUsage)
        } else {
            job.state = .failed(reason: .noResult)
        }
        return job
    }

    /// Plain label for the row's analytics: `article`, `video` or `other`.
    public var analyticsKind: String {
        if case .succeeded(_, let kind, _) = state, kind == "article" || kind == "video" { return kind }
        return "other"
    }
}
