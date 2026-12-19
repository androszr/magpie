import XCTest
@testable import MagpieCore

final class InputClassifierTests: XCTestCase {
    func testHttpsLink() {
        XCTAssertEqual(InputClassifier.classify("https://example.com/a", fileExists: { _ in false }), .link)
    }

    func testHttpLinkWithSpaces() {
        XCTAssertEqual(InputClassifier.classify("  http://example.com/a \n", fileExists: { _ in false }), .link)
    }

    func testFtpIsNil() {
        XCTAssertNil(InputClassifier.classify("ftp://example.com/a", fileExists: { _ in true }))
    }

    func testPlainWordsAreNil() {
        XCTAssertNil(InputClassifier.classify("remember to buy milk", fileExists: { _ in true }))
    }

    func testExistingMp4PathIsFile() {
        XCTAssertEqual(InputClassifier.classify("/Users/me/clip.mp4", fileExists: { $0 == "/Users/me/clip.mp4" }), .file)
    }

    func testFileURLToExistingVideoIsFile() {
        XCTAssertEqual(InputClassifier.classify("file:///Users/me/a%20clip.mov", fileExists: { $0 == "/Users/me/a clip.mov" }), .file)
    }

    func testTxtPathIsNil() {
        XCTAssertNil(InputClassifier.classify("/Users/me/notes.txt", fileExists: { _ in true }))
    }

    func testMissingMovIsNil() {
        XCTAssertNil(InputClassifier.classify("/Users/me/gone.mov", fileExists: { _ in false }))
    }

    func testLinkFollowedByWordsIsNil() {
        XCTAssertNil(InputClassifier.classify("https://example.com/a and some notes", fileExists: { _ in false }))
        XCTAssertNil(InputClassifier.classify("https://example.com/a\nmore", fileExists: { _ in false }))
    }

    func testAviIsNilBecauseThePipelineRefusesIt() {
        XCTAssertNil(InputClassifier.classify("/Users/me/clip.avi", fileExists: { _ in true }))
    }

    func testNormalizeTurnsFileURLIntoPath() {
        XCTAssertEqual(InputClassifier.normalize("  file:///Users/me/a%20clip.mov "), "/Users/me/a clip.mov")
        XCTAssertEqual(InputClassifier.normalize(" https://a.b/c "), "https://a.b/c")
    }
}
