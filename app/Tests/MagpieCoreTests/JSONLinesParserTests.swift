import XCTest
@testable import MagpieCore

final class JSONLinesParserTests: XCTestCase {
    private let progress = #"{"event":"progress","stage":"fetching","message":"hi"}"#

    func testSingleCompleteLine() {
        var p = JSONLinesParser()
        let out = p.feed(Data((progress + "\n").utf8))
        XCTAssertEqual(out, [.event(.progress(stage: "fetching", message: "hi"))])
    }

    func testTwoLinesInOneChunk() {
        var p = JSONLinesParser()
        let out = p.feed(Data((progress + "\n" + progress + "\n").utf8))
        XCTAssertEqual(out.count, 2)
    }

    func testLineSplitAcrossThreeChunks() {
        var p = JSONLinesParser()
        let bytes = Array((progress + "\n").utf8)
        var out: [ParsedLine] = []
        out += p.feed(Data(bytes[0..<10]))
        out += p.feed(Data(bytes[10..<30]))
        XCTAssertTrue(out.isEmpty)
        out += p.feed(Data(bytes[30...]))
        XCTAssertEqual(out, [.event(.progress(stage: "fetching", message: "hi"))])
    }

    func testSplitInsideMultiByteCharacter() {
        var p = JSONLinesParser()
        let line = #"{"event":"progress","stage":"fetching","message":"café"}"# + "\n"
        let bytes = Array(line.utf8)
        let cut = bytes.firstIndex(of: 0xC3)! + 1
        var out = p.feed(Data(bytes[0..<cut]))
        out += p.feed(Data(bytes[cut...]))
        XCTAssertEqual(out, [.event(.progress(stage: "fetching", message: "café"))])
    }

    func testCRLFEndings() {
        var p = JSONLinesParser()
        let out = p.feed(Data((progress + "\r\n").utf8))
        XCTAssertEqual(out, [.event(.progress(stage: "fetching", message: "hi"))])
    }

    func testBlankLinesSkipped() {
        var p = JSONLinesParser()
        let out = p.feed(Data(("\n\n  \n" + progress + "\n\n").utf8))
        XCTAssertEqual(out.count, 1)
    }

    func testNonJSONLineIsUnparseable() {
        var p = JSONLinesParser()
        let out = p.feed(Data("WARNING: something\n".utf8))
        XCTAssertEqual(out, [.unparseable("WARNING: something")])
    }

    func testUnparseableIsTruncatedTo200Characters() {
        var p = JSONLinesParser()
        let out = p.feed(Data((String(repeating: "x", count: 500) + "\n").utf8))
        XCTAssertEqual(out, [.unparseable(String(repeating: "x", count: 200))])
    }

    func testTrailingLineWithoutNewlineEmittedByFinish() {
        var p = JSONLinesParser()
        XCTAssertTrue(p.feed(Data(progress.utf8)).isEmpty)
        XCTAssertEqual(p.finish(), [.event(.progress(stage: "fetching", message: "hi"))])
        XCTAssertTrue(p.finish().isEmpty)
    }

    func testMissingEventKeyIsUnparseable() {
        var p = JSONLinesParser()
        let out = p.feed(Data(#"{"stage":"fetching"}"#.utf8 + Data("\n".utf8)))
        XCTAssertEqual(out, [.unparseable(#"{"stage":"fetching"}"#)])
    }
}
