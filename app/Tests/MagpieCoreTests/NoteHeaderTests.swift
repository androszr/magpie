import XCTest
@testable import MagpieCore

final class NoteHeaderTests: XCTestCase {
    private func full() -> String { String(decoding: Fixture.data("note-video-full.md"), as: UTF8.self) }

    func testTheFullVideoNoteGivesEveryField() {
        let h = NoteHeader.make(text: full(), path: "/kb/notes/full.md", kind: "video")
        XCTAssertEqual(h.title, "Skills for agents")
        XCTAssertEqual(h.kindLabel, "Video")
        XCTAssertEqual(h.byline, "Some Channel")
        XCTAssertEqual(h.duration, "17:40")
        XCTAssertEqual(h.topics, ["automation", "skills-technical"])
        XCTAssertEqual(h.summary, "How skills turn an agent into a repeatable worker.")
        XCTAssertEqual(h.source?.absoluteString, "https://www.youtube.com/watch?v=abc123")
    }

    func testAFrontMatterDurationWinsOverSeconds() {
        let t = "---\nsource: https://a.com/x\nduration: \"1:02\"\nduration_seconds: 500\n---\n# T\n"
        XCTAssertEqual(NoteHeader.make(text: t, path: "/a.md", kind: "video").duration, "1:02")
    }

    func testUnknownDurationGivesNothing() {
        let t = "---\nduration: \"unknown\"\n---\n# T\n"
        XCTAssertEqual(NoteHeader.make(text: t, path: "/a.md", kind: "video").duration, "")
    }

    func testFormatDuration() {
        XCTAssertEqual(NoteHeader.formatDuration(seconds: 59), "0:59")
        XCTAssertEqual(NoteHeader.formatDuration(seconds: 3600), "1:00:00")
        XCTAssertEqual(NoteHeader.formatDuration(seconds: 5375), "1:29:35")
        XCTAssertEqual(NoteHeader.formatDuration(seconds: -1), "")
    }

    func testAnArticleWithoutAChannelGetsTheSiteName() {
        let t = "---\ntitle: \"A\"\nsource: https://www.example.com/a\nkind: article\n---\n# A\n"
        XCTAssertEqual(NoteHeader.make(text: t, path: "/a.md", kind: "article").byline, "example.com")
    }

    func testANoteWithNoFrontMatterTakesTheH1() {
        let h = NoteHeader.make(text: "# Where we are today\n\nText.", path: "/kb/baseline.md", kind: "baseline")
        XCTAssertEqual(h.title, "Where we are today")
        XCTAssertEqual(h.kindLabel, "Baseline")
        XCTAssertEqual(h.byline, "")
        XCTAssertEqual(h.duration, "")
        XCTAssertEqual(h.topics, [])
        XCTAssertEqual(h.summary, "")
        XCTAssertNil(h.source)
    }

    func testOnlyWebSourcesCount() {
        XCTAssertNil(NoteHeader.make(text: "---\nsource: file:///x\n---\n# T", path: "/a.md", kind: "article").source)
        XCTAssertNil(NoteHeader.make(text: "---\nsource: javascript:x\n---\n# T", path: "/a.md", kind: "article").source)
    }

    func testListValue() {
        XCTAssertEqual(NoteHeader.listValue("[\"a\", \"b\"]"), ["a", "b"])
        XCTAssertEqual(NoteHeader.listValue("[a, b]"), ["a", "b"])
        XCTAssertEqual(NoteHeader.listValue("a"), ["a"])
        XCTAssertEqual(NoteHeader.listValue("[]"), [])
        XCTAssertEqual(NoteHeader.listValue(""), [])
        XCTAssertEqual(NoteHeader.listValue("[\"a\", \"b\", \"a\"]"), ["a", "b"])
    }

    func testTopicLabel() {
        XCTAssertEqual(NoteHeader.topicLabel("automation", facets: [Facet(value: "automation", label: "Automation & agents")]), "Automation & agents")
        XCTAssertEqual(NoteHeader.topicLabel("costs-and-invoices", facets: []), "Costs and invoices")
    }

    func testBodyWithoutTitleDropsOnlyTheFirstH1() {
        let t = "Banner line.\n\n# One\n\ntext\n\n# Two\n"
        let kept = NoteHeader.bodyWithoutTitle(NoteDocument.parse(t))
        XCTAssertEqual(kept.count, NoteDocument.parse(t).count - 1)
        guard case .paragraph = kept.first else { return XCTFail("banner stays first") }
        let h1s = kept.filter { if case .heading(1, _) = $0 { return true } else { return false } }
        XCTAssertEqual(h1s.count, 1)
    }

    func testTitleFallsBackToTheFileStem() {
        let h = NoteHeader.make(text: "just text", path: "/kb/notes/my-note.md", kind: "other")
        XCTAssertEqual(h.title, "my-note")
    }

    func testOtherKindHasNoLabel() {
        XCTAssertEqual(NoteHeader.make(text: "# T", path: "/a.md", kind: "other").kindLabel, "")
    }

    func testSplitFramesKeepsTheFramesApart() {
        let split = NoteHeader.splitFrames(NoteDocument.parse(full()))
        XCTAssertEqual(split.frames.count, 2)
        XCTAssertFalse(split.body.contains { if case .image = $0 { return true } else { return false } })
    }
}
