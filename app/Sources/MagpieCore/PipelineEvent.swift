import Foundation

/// The one final line of a run (docs/pipeline-contract.md). Every field has a default on read.
public struct PipelineResult: Equatable {
    /// `ok` or `failed`; anything else on the wire is read as `failed`.
    public var status: String
    public var notePath: String?
    public var title: String?
    public var kind: String?
    public var warnings: [String]
    public var error: String?

    public init(status: String, notePath: String?, title: String?, kind: String?, warnings: [String], error: String?) {
        self.status = status
        self.notePath = notePath
        self.title = title
        self.kind = kind
        self.warnings = warnings
        self.error = error
    }
}

public enum PipelineEvent: Equatable {
    case progress(stage: String, message: String)
    /// The item's title, sent as soon as the pipeline knows it (a YouTube link: before the download).
    case title(String)
    case result(PipelineResult)
    case unknown(type: String)

    /// Tolerant decode of one JSON object. Returns nil when there is no `event` key.
    static func decode(_ object: [String: Any]) -> PipelineEvent? {
        guard let type = object["event"] as? String else { return nil }
        switch type {
        case "progress":
            return .progress(stage: object["stage"] as? String ?? "", message: object["message"] as? String ?? "")
        case "title":
            guard let title = nonEmpty((object["title"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)) else {
                return .unknown(type: type)
            }
            return .title(title)
        case "result":
            let ok = (object["status"] as? String) == "ok"
            var error = object["error"] as? String
            if !ok, error?.isEmpty ?? true { error = "unknown" }
            if ok { error = nil }
            let warnings = (object["warnings"] as? [Any])?.compactMap { $0 as? String } ?? []
            return .result(PipelineResult(
                status: ok ? "ok" : "failed",
                notePath: nonEmpty(object["note_path"] as? String),
                title: nonEmpty(object["title"] as? String),
                kind: nonEmpty(object["kind"] as? String),
                warnings: warnings,
                error: error
            ))
        default:
            return .unknown(type: type)
        }
    }

    private static func nonEmpty(_ s: String?) -> String? {
        guard let s = s, !s.isEmpty else { return nil }
        return s
    }
}
