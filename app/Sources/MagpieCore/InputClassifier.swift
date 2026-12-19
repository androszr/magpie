import Foundation

public enum InputClassifier {
    /// The pipeline's own list (`docs/pipeline-contract.md`): anything else it refuses.
    static let videoExtensions: Set<String> = ["mp4", "mov", "m4v", "mkv", "webm"]

    /// `link` for an http(s) URL with a host and no whitespace inside it, `file` for an
    /// existing video file, else nil. `URL(string:)` percent-encodes spaces, so a link
    /// followed by words would otherwise pass as one long link.
    public static func classify(_ text: String, fileExists: (String) -> Bool) -> InputKind? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        if let url = URL(string: trimmed), let scheme = url.scheme?.lowercased() {
            if scheme == "http" || scheme == "https" {
                guard !trimmed.contains(where: { $0.isWhitespace }) else { return nil }
                return (url.host?.isEmpty == false) ? .link : nil
            }
            if scheme == "file" {
                return isVideoFile(url.path, fileExists: fileExists) ? .file : nil
            }
            return nil
        }
        if trimmed.hasPrefix("/"), isVideoFile(trimmed, fileExists: fileExists) { return .file }
        return nil
    }

    /// What is handed to the pipeline: trimmed, and a `file:` URL turned into a plain path.
    public static func normalize(_ text: String) -> String {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if let url = URL(string: trimmed), url.scheme?.lowercased() == "file" { return url.path }
        return trimmed
    }

    private static func isVideoFile(_ path: String, fileExists: (String) -> Bool) -> Bool {
        guard path.hasPrefix("/") else { return false }
        let ext = (path as NSString).pathExtension.lowercased()
        return videoExtensions.contains(ext) && fileExists(path)
    }
}
