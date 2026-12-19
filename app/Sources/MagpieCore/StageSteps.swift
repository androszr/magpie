import Foundation

/// Where one step of a running job stands.
public enum StepStatus: Equatable {
    case done, current, upcoming
}

/// One step of the pipeline as the popover draws it: a short label and its status.
public struct StageStep: Equatable {
    public let label: String
    public let status: StepStatus

    public init(label: String, status: StepStatus) {
        self.label = label
        self.status = status
    }
}

/// The steps a video goes through, each with the pipeline stages that belong to it.
private let videoSteps: [(String, Set<String>)] = [
    ("Fetch", ["queued", "updating_tools", "downloading", "fetching"]),
    ("Transcribe", ["transcribing"]),
    ("Frames", ["cutting_frames"]),
    ("Understand", ["understanding"]),
    ("File", ["filing", "done"]),
]

/// The steps an article goes through.
private let articleSteps: [(String, Set<String>)] = [
    ("Fetch", ["queued", "fetching"]),
    ("Read", ["extracting"]),
    ("Understand", ["understanding"]),
    ("File", ["filing", "done"]),
]

private let videoOnlyStages: Set<String> = ["updating_tools", "downloading", "transcribing", "cutting_frames"]

/// True for a local file, a YouTube link, or a job whose pipeline has already
/// reported a stage only videos have.
public func jobIsVideo(input: String, inputKind: InputKind, stage: String?) -> Bool {
    if inputKind == .file { return true }
    if let stage, videoOnlyStages.contains(stage) { return true }
    guard let host = URL(string: input)?.host?.lowercased() else { return false }
    return host.contains("youtube.com") || host == "youtu.be" || host.contains("youtube-nocookie.com")
}

/// The steps for a running job. A missing stage puts it on the first step; a stage
/// the list does not know leaves every step upcoming, so a new pipeline stage never
/// draws a wrong position.
public func stageSteps(stage: String?, isVideo: Bool) -> [StageStep] {
    let steps = isVideo ? videoSteps : articleSteps
    let currentIndex: Int?
    if let stage, !stage.isEmpty {
        currentIndex = steps.firstIndex { $0.1.contains(stage) }
    } else {
        currentIndex = 0
    }
    return steps.enumerated().map { index, step in
        let status: StepStatus
        if let currentIndex {
            status = index < currentIndex ? .done : (index == currentIndex ? .current : .upcoming)
        } else {
            status = .upcoming
        }
        return StageStep(label: step.0, status: status)
    }
}

extension Job {
    /// The steps to draw for this job while it runs.
    public var steps: [StageStep] {
        stageSteps(stage: latestStage, isVideo: jobIsVideo(input: input, inputKind: inputKind, stage: latestStage))
    }
}
