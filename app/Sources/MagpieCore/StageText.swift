import Foundation

/// The plain sentence for a pipeline stage. Anything unknown is "Working".
public func stageText(_ stage: String?) -> String {
    switch stage ?? "" {
    case "queued": return "Waiting to start"
    case "updating_tools": return "Updating the download tool"
    case "fetching": return "Fetching the article"
    case "extracting": return "Reading the article text"
    case "downloading": return "Downloading the video"
    case "transcribing": return "Transcribing the voice"
    case "cutting_frames": return "Looking at frames"
    case "understanding": return "Understanding it with Claude"
    case "filing": return "Filing the note"
    case "done": return "Done"
    default: return "Working"
    }
}

/// `0:07`, `1:05`, `1:02:03`. Integer maths only; seconds always have two digits.
public func formatElapsed(_ seconds: Int) -> String {
    let total = max(0, seconds)
    let h = total / 3600
    let m = (total % 3600) / 60
    let s = total % 60
    let ss = s < 10 ? "0\(s)" : "\(s)"
    if h > 0 {
        let mm = m < 10 ? "0\(m)" : "\(m)"
        return "\(h):\(mm):\(ss)"
    }
    return "\(m):\(ss)"
}

/// One plain sentence for a failure reason; an unknown or missing one points at Doctor.
public func failureText(_ reason: String?) -> String {
    guard let code = reason, !code.isEmpty, code != "unknown" else {
        return "Something went wrong \u{2014} open Doctor"
    }
    let text = FailureReason(code: code).plainText
    for prefix in ["Failed: ", "Interrupted: "] where text.hasPrefix(prefix) {
        let rest = String(text.dropFirst(prefix.count))
        return rest.prefix(1).uppercased() + rest.dropFirst()
    }
    return text
}
