import XCTest
@testable import MagpieCore

final class JobStateTests: XCTestCase {
    func testUnknownBaseFailureHasPlainWords() {
        XCTAssertEqual(FailureReason(code: "unknown_base").plainText, "Failed: that knowledge base is no longer listed")
    }

    func testClaudeLimitFailureSaysToRetryAfterTheReset() {
        XCTAssertEqual(FailureReason(code: "claude_limit").plainText,
                       "Failed: Claude usage limit reached \u{2014} retry after it resets")
        XCTAssertEqual(FailureReason(code: "claude_failed").plainText, "Failed: Claude could not read it")
    }

    func testArticleOkSucceeds() {
        let job = replay("article-ok.jsonl", exit: 0)
        XCTAssertEqual(job.state, .succeeded(notePath: "/tmp/kb/notes/2026-12-19-an-article.md", kind: "article", warnings: []))
        XCTAssertEqual(job.title, "An article")
        XCTAssertNotNil(job.finishedAt)
    }

    func testTitleLineNamesTheRunningJob() {
        var parser = JSONLinesParser()
        var job = Job(input: "https://youtu.be/abc", inputKind: .link)
        let lines = #"{"event":"progress","stage":"updating_tools","message":""}"# + "\n"
            + #"{"event":"title","title":"How Revolut Cut Costs"}"# + "\n"
            + #"{"event":"title","title":"   "}"# + "\n"
            + #"{"event":"title"}"# + "\n"
        for case .event(let e) in parser.feed(Data(lines.utf8)) { job = job.applying(e) }
        XCTAssertEqual(job.state, .running)
        XCTAssertEqual(job.title, "How Revolut Cut Costs")
        XCTAssertEqual(job.input, "https://youtu.be/abc")
    }

    func testTitleAfterTheResultIsIgnored() {
        var job = replay("article-ok.jsonl", exit: 0)
        job = job.applying(.title("Late"))
        XCTAssertEqual(job.title, "An article")
    }

    func testVideoWithWarningsSucceeds() {
        let job = replay("video-ok-warnings.jsonl", exit: 0)
        XCTAssertEqual(job.state, .succeeded(notePath: "/tmp/kb/notes/2026-12-19-a-video.md", kind: "video", warnings: ["captions_fallback"]))
    }

    func testFailedResultCarriesReason() {
        let job = replay("failed.jsonl", exit: 1)
        XCTAssertEqual(job.state, .failed(reason: .pipeline("fetch_failed")))
    }

    func testNoResultWithExit1IsNoResult() {
        let job = replay("no-result.jsonl", exit: 1)
        XCTAssertEqual(job.state, .failed(reason: .noResult))
        XCTAssertEqual(job.latestStage, "extracting")
    }

    func testNoResultWithExit0IsNoResult() {
        XCTAssertEqual(replay("no-result.jsonl", exit: 0).state, .failed(reason: .noResult))
    }

    func testNoisyRunStillSucceedsAndRecordsUnknownStage() {
        var parser = JSONLinesParser()
        var job = Job(input: "https://example.com", inputKind: .link)
        var unparseable = 0
        for line in parser.feed(Fixture.data("noisy.jsonl")) {
            switch line {
            case .event(let e): job = job.applying(e)
            case .unparseable: unparseable += 1
            }
        }
        XCTAssertEqual(unparseable, 1)
        XCTAssertEqual(job.latestStage, "brand_new_stage")
        XCTAssertEqual(job.state, .succeeded(notePath: "/tmp/kb/notes/noisy.md", kind: "article", warnings: []))
    }

    func testExit2WithoutResultIsBadUsage() {
        XCTAssertEqual(replay("no-result.jsonl", exit: 2).state, .failed(reason: .badUsage))
    }

    func testSignalIsCrashed() {
        XCTAssertEqual(replay("no-result.jsonl", exit: 9, signal: true).state, .failed(reason: .crashed))
    }

    func testEventsAfterTerminalStateAreIgnored() {
        var job = replay("failed.jsonl", exit: 1)
        job = job.applying(.progress(stage: "filing", message: "late"))
        job = job.applying(.result(PipelineResult(status: "ok", notePath: "/x", title: "T", kind: "article", warnings: [], error: nil)))
        job = job.finishing(exitCode: 0, terminatedBySignal: false)
        XCTAssertEqual(job.state, .failed(reason: .pipeline("fetch_failed")))
    }

    func testResultWithoutStatusIsFailedUnknown() {
        var p = JSONLinesParser()
        let out = p.feed(Data(#"{"event":"result","note_path":"/x"}"#.utf8 + Data("\n".utf8)))
        guard case .event(let e) = out[0] else { return XCTFail("not an event") }
        let job = Job(input: "https://a.b", inputKind: .link).applying(e)
        XCTAssertEqual(job.state, .failed(reason: .unknown))
    }

    func testPlainTextForKnownAndUnknownReasons() {
        XCTAssertEqual(FailureReason.pipeline("zzz").plainText, "Failed (zzz)")
        XCTAssertTrue(FailureReason.pipeline("fetch_failed").plainText.hasPrefix("Failed"))
        XCTAssertNotEqual(FailureReason.pipeline("fetch_failed").plainText, "Failed (fetch_failed)")
        for code in ["bad_url", "blocked_address", "http_error", "too_large",
                     "unsupported_content", "no_text", "invalid_claude_output",
                     "transcribe_model_not_local", "frames_failed", "unsupported_video_format"] {
            XCTAssertNotEqual(FailureReason.pipeline(code).plainText, "Failed (\(code))", code)
        }
        XCTAssertEqual(FailureReason(code: "no_result"), .noResult)
        XCTAssertEqual(FailureReason.interrupted.code, "interrupted")
    }
}
