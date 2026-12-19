import XCTest
@testable import MagpieCore

final class StageStepsTests: XCTestCase {
    private func statuses(_ steps: [StageStep]) -> [StepStatus] { steps.map(\.status) }

    func testVideoLabels() {
        XCTAssertEqual(stageSteps(stage: nil, isVideo: true).map(\.label),
                       ["Fetch", "Transcribe", "Frames", "Understand", "File"])
    }

    func testArticleLabels() {
        XCTAssertEqual(stageSteps(stage: nil, isVideo: false).map(\.label),
                       ["Fetch", "Read", "Understand", "File"])
    }

    func testNoStageIsFirstStep() {
        XCTAssertEqual(statuses(stageSteps(stage: nil, isVideo: false)), [.current, .upcoming, .upcoming, .upcoming])
    }

    func testTranscribingMarksFetchDone() {
        XCTAssertEqual(statuses(stageSteps(stage: "transcribing", isVideo: true)),
                       [.done, .current, .upcoming, .upcoming, .upcoming])
    }

    func testDownloadingIsFetch() {
        XCTAssertEqual(stageSteps(stage: "downloading", isVideo: true).first?.status, .current)
    }

    func testFilingIsLastStep() {
        XCTAssertEqual(statuses(stageSteps(stage: "filing", isVideo: false)), [.done, .done, .done, .current])
    }

    func testUnknownStageMarksNothingCurrent() {
        XCTAssertFalse(stageSteps(stage: "brand_new_stage", isVideo: true).contains { $0.status != .upcoming })
    }

    func testFileIsVideo() {
        XCTAssertTrue(jobIsVideo(input: "/tmp/talk.mov", inputKind: .file, stage: nil))
    }

    func testYouTubeLinkIsVideo() {
        XCTAssertTrue(jobIsVideo(input: "https://youtu.be/abc", inputKind: .link, stage: nil))
        XCTAssertTrue(jobIsVideo(input: "https://www.youtube.com/watch?v=abc", inputKind: .link, stage: nil))
    }

    func testArticleLinkIsNotVideo() {
        XCTAssertFalse(jobIsVideo(input: "https://example.com/post", inputKind: .link, stage: "fetching"))
    }

    func testVideoOnlyStageMakesAnyLinkVideo() {
        XCTAssertTrue(jobIsVideo(input: "https://example.com/clip", inputKind: .link, stage: "transcribing"))
    }

    func testJobStepsUsesItsStage() {
        var job = Job(input: "https://youtu.be/abc", inputKind: .link, state: .running)
        job.latestStage = "understanding"
        XCTAssertEqual(statuses(job.steps), [.done, .done, .done, .current, .upcoming])
    }
}
