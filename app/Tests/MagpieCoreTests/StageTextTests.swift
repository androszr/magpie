import XCTest
@testable import MagpieCore

final class StageTextTests: XCTestCase {
    func testStage_queued() { XCTAssertEqual(stageText("queued"), "Waiting to start") }
    func testStage_updating_tools() { XCTAssertEqual(stageText("updating_tools"), "Updating the download tool") }
    func testStage_fetching() { XCTAssertEqual(stageText("fetching"), "Fetching the article") }
    func testStage_extracting() { XCTAssertEqual(stageText("extracting"), "Reading the article text") }
    func testStage_downloading() { XCTAssertEqual(stageText("downloading"), "Downloading the video") }
    func testStage_transcribing() { XCTAssertEqual(stageText("transcribing"), "Transcribing the voice") }
    func testStage_cutting_frames() { XCTAssertEqual(stageText("cutting_frames"), "Looking at frames") }
    func testStage_understanding() { XCTAssertEqual(stageText("understanding"), "Understanding it with Claude") }
    func testStage_filing() { XCTAssertEqual(stageText("filing"), "Filing the note") }
    func testStage_done() { XCTAssertEqual(stageText("done"), "Done") }

    func testUnknownStageIsWorking() { XCTAssertEqual(stageText("brand_new_stage"), "Working") }
    func testNilStageIsWorking() { XCTAssertEqual(stageText(nil), "Working") }
    func testElapsedZero() { XCTAssertEqual(formatElapsed(0), "0:00") }
    func testElapsedSevenAndSixtyFive() {
        XCTAssertEqual(formatElapsed(7), "0:07")
        XCTAssertEqual(formatElapsed(65), "1:05")
    }
    func testElapsed59() { XCTAssertEqual(formatElapsed(59), "0:59") }
    func testElapsed60() { XCTAssertEqual(formatElapsed(60), "1:00") }
    func testElapsed3599() { XCTAssertEqual(formatElapsed(3599), "59:59") }
    func testElapsed3600And3723() {
        XCTAssertEqual(formatElapsed(3600), "1:00:00")
        XCTAssertEqual(formatElapsed(3723), "1:02:03")
    }
    func testElapsedNegativeIsZero() { XCTAssertEqual(formatElapsed(-4), "0:00") }

    func testFailureText() {
        XCTAssertEqual(failureText(nil), "Something went wrong \u{2014} open Doctor")
        XCTAssertEqual(failureText("unknown"), "Something went wrong \u{2014} open Doctor")
        XCTAssertEqual(failureText("fetch_failed"), "The page could not be fetched")
    }

    func testMenuBarIcon() {
        XCTAssertEqual(menuBarSymbol(running: 0, queued: 0), idleMenuBarSymbol)
        XCTAssertEqual(menuBarSymbol(running: 1, queued: 0), "arrow.triangle.2.circlepath")
        XCTAssertEqual(menuBarSymbol(running: 0, queued: 2), "arrow.triangle.2.circlepath")
        XCTAssertEqual(menuBarBadge(running: 0, queued: 0), "")
        XCTAssertEqual(menuBarBadge(running: 2, queued: 3), "5")
    }
}
