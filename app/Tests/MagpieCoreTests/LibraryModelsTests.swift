import XCTest
@testable import MagpieCore

final class LibraryModelsTests: XCTestCase {
    func testSearchDecodes() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(SearchResponse.self, from: Fixture.data("library-search.json")))
        XCTAssertEqual(r.backend, "fts")
        XCTAssertEqual(r.results.count, 2)
        XCTAssertEqual(r.results[0].title, "Agents at work")
        XCTAssertEqual(r.results[0].score, 1.5)
        XCTAssertEqual(r.results[0].hits, 3)
    }

    func testScoreMayBeNullAndExtraKeysAreIgnored() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(SearchResponse.self, from: Fixture.data("library-search.json")))
        XCTAssertNil(r.results[1].score)
        XCTAssertEqual(r.results[1].kind, "video")
    }

    func testListDecodes() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(ListResponse.self, from: Fixture.data("library-list.json")))
        XCTAssertEqual(r.total, 2)
        XCTAssertEqual(r.results[0].vendors, ["Anthropic"])
        XCTAssertEqual(r.results[0].baseline, "extends")
    }

    func testRichListRowDecodes() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(ListResponse.self, from: Fixture.data("library-list-rich.json")))
        let video = NoteRow(r.results[0]), article = NoteRow(r.results[1])
        XCTAssertEqual(video.durationText, "1:02:12")
        XCTAssertEqual(video.channel, "Some Channel")
        XCTAssertEqual(video.detailLine, "1:02:12 \u{00B7} Some Channel \u{00B7} 2026-12-01")
        XCTAssertEqual(article.detailLine, "example.com \u{00B7} 2026-11-20")
        XCTAssertEqual(article.subtitle, "No summary yet")
    }

    func testMissingNewKeysDefault() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(ListResponse.self, from: Fixture.data("library-list-rich.json")))
        let old = NoteRow(r.results[2])
        XCTAssertEqual(old.source, "")
        XCTAssertEqual(old.channel, "")
        XCTAssertEqual(old.durationSeconds, 0)
        XCTAssertEqual(old.detailLine, "2026-10-01")
    }

    func testDurationText() {
        func text(_ s: Int) -> String { NoteRow(title: "t", path: "/p", durationSeconds: s).durationText }
        XCTAssertEqual(text(0), "")
        XCTAssertEqual(text(707), "11:47")
        XCTAssertEqual(text(3732), "1:02:12")
    }

    func testOriginChannelForVideoHostForArticle() {
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "video", channel: "unknown").origin, "")
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "video", channel: "Chan").origin, "Chan")
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "article", source: "https://www.site.org/x").origin, "site.org")
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "article", source: "/Users/me/file.pdf").origin, "")
    }

    func testSubtitleFallsBack() {
        var s = SearchResult()
        s.title = "t"; s.path = "/p"; s.summary = "From the note."
        XCTAssertEqual(NoteRow(s).subtitle, "From the note.")
        s.line = "the matched line"
        XCTAssertEqual(NoteRow(s).subtitle, "the matched line")
        s.line = ""; s.summary = ""
        XCTAssertEqual(NoteRow(s).subtitle, "No summary yet")
    }

    func testSymbolByKind() {
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "video").symbolName, "play.rectangle")
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "article").symbolName, "doc.text")
        XCTAssertEqual(NoteRow(title: "t", path: "/p", kind: "").symbolName, "note.text")
    }

    func testFacetsDecode() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(FacetsResponse.self, from: Fixture.data("library-facets.json")))
        XCTAssertEqual(r.notes, 12)
        XCTAssertEqual(r.topics.first, Facet(value: "agents", label: "Agents", count: 5))
        XCTAssertEqual(r.kinds.map(\.value), ["article", "video"])
        XCTAssertEqual(r.facets(for: "vendor").first?.label, "Anthropic")
        XCTAssertEqual(r.months.first?.value, "2026-12")
    }

    func testRelatedDecodes() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(RelatedResponse.self, from: Fixture.data("library-related.json")))
        XCTAssertEqual(r.results.count, 2)
        XCTAssertEqual(r.results[0].shared, ["vendor: Anthropic", "tag: agents"])
        XCTAssertTrue(r.results[1].duplicate)
    }

    func testAnswerDecodes() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(AnswerResponse.self, from: Fixture.data("library-answer-ok.json")))
        XCTAssertEqual(r.status, "ok")
        XCTAssertEqual(r.paragraphs.count, 2)
        XCTAssertEqual(r.source(2)?.title, "Second")
        XCTAssertEqual(r.savedPath, "/kb/answers/a.md")
        XCTAssertEqual(r.citedCount, 2)
        XCTAssertEqual(r.notCovered, ["Pricing"])
    }

    func testFailedAnswerDecodes() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(AnswerResponse.self, from: Fixture.data("library-answer-failed.json")))
        XCTAssertEqual(r.status, "failed")
        XCTAssertEqual(r.error, "nothing_cited")
        XCTAssertNil(r.savedPath)
        XCTAssertTrue(r.paragraphs.isEmpty)
    }

    func testMissingKeysGiveDefaultsAndUnknownBackendIsScan() throws {
        let r = try XCTUnwrap(LibraryJSON.decode(SearchResponse.self, from: Fixture.data("library-sparse.json")))
        XCTAssertEqual(r.backend, "scan")
        XCTAssertEqual(r.results.count, 2)
        XCTAssertEqual(r.results[0].title, "")
        XCTAssertEqual(r.results[0].path, "/kb/notes/a.md")
        XCTAssertEqual(r.results[1].title, "")
        XCTAssertEqual(r.results[1].path, "")
        XCTAssertEqual(NoteRow(r.results[0]).displayTitle, "a")
    }

    func testEmptyObjectAndEmptyResults() throws {
        XCTAssertEqual(try XCTUnwrap(LibraryJSON.decode(ListResponse.self, from: Data("{}".utf8))).results, [])
        let none = try XCTUnwrap(LibraryJSON.decode(SearchResponse.self, from: Data(#"{"terms":[],"backend":"fts","results":[]}"#.utf8)))
        XCTAssertTrue(none.results.isEmpty)
        XCTAssertNil(LibraryJSON.decode(ListResponse.self, from: Data("not json".utf8)))
        XCTAssertNil(LibraryJSON.decode(ListResponse.self, from: Data("[]".utf8)))
    }

    func testRowFromEitherSource() throws {
        let s = try XCTUnwrap(LibraryJSON.decode(SearchResponse.self, from: Fixture.data("library-search.json")))
        let l = try XCTUnwrap(LibraryJSON.decode(ListResponse.self, from: Fixture.data("library-list.json")))
        XCTAssertEqual(NoteRow(s.results[0]).summary, "Agents plan and act.")
        XCTAssertEqual(NoteRow(l.results[0]).summary, "Agents plan and act.")
        XCTAssertEqual(NoteRow(l.results[0]).path, "/kb/notes/agents.md")
    }

    func testAnswerEntitiesAreUnescapedAmpersandLast() throws {
        let json = #"{"status":"ok","paragraphs":[{"text":"a &lt;b&gt; &amp;amp; c","sources":[1]}],"sources":[{"n":1,"title":"R&amp;D &lt;x&gt;","path":"/kb/notes/a.md","label":"R&amp;D"}],"not_covered":["P&amp;L"]}"#
        let r = try XCTUnwrap(LibraryJSON.decode(AnswerResponse.self, from: Data(json.utf8)))
        XCTAssertEqual(r.sources[0].title, "R&D <x>")
        XCTAssertEqual(r.sources[0].label, "R&D")
        XCTAssertEqual(r.paragraphs[0].text, "a <b> &amp; c")
        XCTAssertEqual(r.notCovered, ["P&L"])
    }

    func testAnswerEncodesAndDecodesToTheSameValue() throws {
        let fixture = try XCTUnwrap(LibraryJSON.decode(AnswerResponse.self, from: Fixture.data("library-answer-ok.json")))
        let tricky = try XCTUnwrap(LibraryJSON.decode(AnswerResponse.self, from: Data("""
        {"status":"ok","mode":"ask","paragraphs":[{"text":"a &lt; b &amp;amp; c &amp;lt;tag&amp;gt;","sources":[1]}],
         "sources":[{"n":1,"title":"x &lt; y","path":"/kb/a.md","label":"&amp;lt;"}],"not_covered":["&lt;gap&gt;"],
         "uncited":["u &amp; v"],"saved_path":"/kb/answers/a.md"}
        """.utf8)))
        XCTAssertEqual(tricky.paragraphs[0].text, "a < b &amp; c &lt;tag&gt;")
        for original in [fixture, tricky] {
            let data = try JSONEncoder().encode(original)
            XCTAssertEqual(try JSONDecoder().decode(AnswerResponse.self, from: data), original)
        }
    }

    func testArchiveResponseDecodesBothShapesAndGarbage() throws {
        let ok = #"{"archived":"/kb/archive/a","note":"/kb/notes/a.md","kept":"/kb/notes/b.md","moved":["a.md"],"reindexed":true,"warnings":["x"],"extra":1}"#
        let a = try XCTUnwrap(LibraryJSON.decode(ArchiveResponse.self, from: Data(ok.utf8)))
        XCTAssertEqual(a.archived, "/kb/archive/a"); XCTAssertEqual(a.moved, ["a.md"]); XCTAssertTrue(a.reindexed)
        let bad = #"{"error":"move_failed","folder":null,"moved":[],"left":["a.md"]}"#
        let b = try XCTUnwrap(LibraryJSON.decode(ArchiveResponse.self, from: Data(bad.utf8)))
        XCTAssertEqual(b.error, "move_failed"); XCTAssertEqual(b.left, ["a.md"]); XCTAssertNil(b.archived)
        XCTAssertNotNil(LibraryJSON.decode(ArchiveResponse.self, from: Data("{}".utf8)))
        let wrong = try XCTUnwrap(LibraryJSON.decode(ArchiveResponse.self, from: Data(#"{"archived":5,"moved":"x","reindexed":"y","error":[1]}"#.utf8)))
        XCTAssertNil(wrong.archived); XCTAssertEqual(wrong.moved, []); XCTAssertFalse(wrong.reindexed)
    }
}
