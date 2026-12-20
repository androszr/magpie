import XCTest
@testable import MagpieCore

final class ReadingAidsTests: XCTestCase {
    func testTermsLongestFirst() { XCTAssertEqual(SearchHighlight.terms("  Agents   memories "), ["memories", "Agents"]) }
    func testTermsTieKeepsQueryOrder() { XCTAssertEqual(SearchHighlight.terms("agents memory"), ["agents", "memory"]) }
    func testTermsEmptyQuery() { XCTAssertEqual(SearchHighlight.terms(""), []); XCTAssertEqual(SearchHighlight.terms("   "), []) }
    func testTermsDropShortWords() { XCTAssertEqual(SearchHighlight.terms("a ok"), ["ok"]) }
    func testTermsTrimPunctuation() { XCTAssertEqual(SearchHighlight.terms("\"agents\","), ["agents"]) }
    func testTermsDedupeCase() { XCTAssertEqual(SearchHighlight.terms("Agent agent AGENT").count, 1) }
    func testTermsDedupeAccents() { XCTAssertEqual(SearchHighlight.terms("café cafe").count, 1) }

    func testSegmentsCaseInsensitive() {
        XCTAssertEqual(SearchHighlight.segments("three AGENTS here", terms: ["Agents"]), [
            HighlightSegment(text: "three ", isMatch: false), HighlightSegment(text: "AGENTS", isMatch: true), HighlightSegment(text: " here", isMatch: false),
        ])
    }
    func testSegmentsDiacriticInsensitive() {
        XCTAssertEqual(SearchHighlight.segments("Café", terms: ["cafe"]), [HighlightSegment(text: "Café", isMatch: true)])
    }
    func testSegmentsOverlapMerge() {
        let s = SearchHighlight.segments("agents", terms: ["agent", "age"])
        XCTAssertEqual(s, [HighlightSegment(text: "agent", isMatch: true), HighlightSegment(text: "s", isMatch: false)])
    }
    func testSegmentsTwoHitsJoinBack() {
        let text = "one cat two cat three"
        let s = SearchHighlight.segments(text, terms: ["cat"])
        XCTAssertEqual(s.count, 5)
        XCTAssertEqual(s.map(\.text).joined(), text)
    }
    func testSegmentsNoTermsOrEmptyText() {
        XCTAssertEqual(SearchHighlight.segments("abc", terms: []), [HighlightSegment(text: "abc", isMatch: false)])
        XCTAssertEqual(SearchHighlight.segments("", terms: ["abc"]), [])
    }

    func testContainsMatch() {
        let blocks: [NoteBlock] = [.bullet(inlines: [.text("agents act")]), .image(alt: "zebra", target: "z.jpg")]
        XCTAssertTrue(SearchHighlight.containsMatch(blocks, terms: ["agents"]))
        XCTAssertFalse(SearchHighlight.containsMatch(blocks, terms: ["zebra"]))
        XCTAssertFalse(SearchHighlight.containsMatch(blocks, terms: []))
    }

    private func h(_ level: Int, _ t: String) -> NoteBlock { .heading(level: level, inlines: [.text(t)]) }
    private func img(_ t: String) -> NoteBlock { .image(alt: t, target: t) }

    func testGalleryBodyThenEveryFrame() {
        let blocks: [NoteBlock] = [h(1, "T"), img("a.jpg"), img("https://e.com/r.jpg"), h(2, "Every frame"), img("f1.jpg"), img("f2.jpg"), img("f3.jpg")]
        XCTAssertEqual(NoteImages.gallery(blocks).map(\.target), ["a.jpg", "f1.jpg", "f2.jpg", "f3.jpg"])
    }
    func testGalleryImageAfterLaterHeadingStaysInBodyOrder() {
        let blocks: [NoteBlock] = [img("a.jpg"), h(2, "Every frame"), img("f1.jpg"), h(2, "Notes"), img("b.jpg")]
        XCTAssertEqual(NoteImages.gallery(blocks).map(\.target), ["a.jpg", "b.jpg", "f1.jpg"])
    }
    func testSameFileTwiceKeepsWhichBlockWasClicked() {
        // A video note draws an observed frame under "What the video shows" and again in "Every frame".
        let blocks: [NoteBlock] = [h(2, "What the video shows"), img("f1.jpg"), h(2, "Every frame"), img("f0.jpg"), img("f1.jpg"), h(2, "Source details")]
        let g = NoteImages.gallery(blocks)
        XCTAssertEqual(g.map(\.target), ["f1.jpg", "f0.jpg", "f1.jpg"])
        XCTAssertEqual(g.map(\.inEveryFrame), [false, true, true])
        XCTAssertEqual(NoteImages.index(ofBlock: 1, in: g), 0)
        XCTAssertEqual(NoteImages.index(ofBlock: 4, in: g), 2)
        XCTAssertNil(NoteImages.index(ofBlock: 0, in: g))
    }
    func testStepClamps() {
        XCTAssertEqual(NoteImages.step(0, by: -1, count: 3), 0)
        XCTAssertEqual(NoteImages.step(2, by: 1, count: 3), 2)
        XCTAssertEqual(NoteImages.step(1, by: 1, count: 3), 2)
        XCTAssertEqual(NoteImages.step(0, by: 1, count: 0), 0)
    }
}
