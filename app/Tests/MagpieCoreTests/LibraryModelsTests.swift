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
