import XCTest
@testable import MagpieCore

final class LibraryFiltersTests: XCTestCase {
    func testNoFiltersNoArguments() {
        XCTAssertEqual(LibraryFilters().arguments(), [])
        XCTAssertTrue(LibraryFilters().isEmpty)
    }

    func testEachFilterHasItsFlag() {
        for name in LibraryFilters.facetNames {
            var f = LibraryFilters()
            f[name] = ["x"]
            XCTAssertEqual(f.arguments(), ["--\(name)", "x"], name)
        }
    }

    func testSeveralTogether() {
        let f = LibraryFilters(topic: ["agents"], kind: ["video"], vendor: ["Anthropic"])
        XCTAssertEqual(f.arguments(), ["--topic", "agents", "--kind", "video", "--vendor", "Anthropic"])
    }

    func testValuesWithSpacesStayOneArgument() {
        XCTAssertEqual(LibraryFilters(tool: ["Claude Code"]).arguments(), ["--tool", "Claude Code"])
    }

    func testEachValueRepeatsItsFlag() {
        XCTAssertEqual(LibraryFilters(tag: ["a", "b"]).arguments(), ["--tag", "a", "--tag", "b"])
    }

    func testToggleAddsAndRemoves() {
        var f = LibraryFilters()
        f.toggle("tag", "a"); f.toggle("tag", "b")
        XCTAssertEqual(f.tag, ["a", "b"])
        XCTAssertTrue(f.contains("tag", "a"))
        XCTAssertEqual(f.valueCount, 2)
        f.toggle("tag", "a")
        XCTAssertEqual(f.tag, ["b"])
        f.toggle("tag", "b")
        XCTAssertTrue(f.isEmpty)
    }

    func testLegacySingleStringDecodesToOneElementList() throws {
        let f = try JSONDecoder().decode(LibraryFilters.self, from: Data(#"{"topic":"x"}"#.utf8))
        XCTAssertEqual(f.topic, ["x"])
    }

    func testArrayDecodes() throws {
        let f = try JSONDecoder().decode(LibraryFilters.self, from: Data(#"{"tag":["a","b","a"]}"#.utf8))
        XCTAssertEqual(f.tag, ["a", "b"])
    }

    func testWrongTypesAndUnknownKeysAreTolerated() throws {
        let f = try JSONDecoder().decode(LibraryFilters.self, from: Data(#"{"topic":5,"tag":[1,"a"],"future":1,"kind":null,"vendor":""}"#.utf8))
        XCTAssertEqual(f, LibraryFilters(tag: ["a"]))
    }

    func testSingleValueEncodesAsPlainString() throws {
        let data = try JSONEncoder().encode(LibraryFilters(topic: ["x"]))
        XCTAssertEqual(String(decoding: data, as: UTF8.self), #"{"topic":"x"}"#)
    }

    func testSeveralValuesEncodeAsArray() throws {
        let f = LibraryFilters(tag: ["a", "b"])
        let data = try JSONEncoder().encode(f)
        XCTAssertEqual(String(decoding: data, as: UTF8.self), #"{"tag":["a","b"]}"#)
        XCTAssertEqual(try JSONDecoder().decode(LibraryFilters.self, from: data), f)
    }

    func testEmptyValueIsDropped() {
        var f = LibraryFilters(tag: ["a"])
        f["tag"] = [""]
        XCTAssertEqual(f.tag, [])
    }

    func testWordsAndQuestionsStartingWithADashStayWords() {
        XCTAssertEqual(LibraryArguments.search(words: ["-foo"], filters: LibraryFilters()), ["search", "--limit", "50", "--json", "--", "-foo"])
        XCTAssertEqual(LibraryArguments.ask(question: "--save me", save: true), ["ask", "--save", "--json", "--", "--save me"])
    }

    func testSearchAndListArguments() {
        XCTAssertEqual(LibraryArguments.search(words: ["a", "b"], filters: LibraryFilters(kind: ["video"])),
                       ["search", "--kind", "video", "--limit", "50", "--json", "--", "a", "b"])
        XCTAssertEqual(LibraryArguments.list(filters: LibraryFilters()), ["list", "--limit", "200", "--json"])
        XCTAssertEqual(LibraryArguments.list(filters: LibraryFilters(), sort: .longest), ["list", "--sort", "longest", "--limit", "200", "--json"])
        XCTAssertEqual(LibraryArguments.timeout(for: ["ask", "q"]), 330)
        XCTAssertEqual(LibraryArguments.timeout(for: ["search"]), 15)
    }
}
