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
            f[name] = "x"
            XCTAssertEqual(f.arguments(), ["--\(name)", "x"], name)
        }
    }

    func testSeveralTogether() {
        let f = LibraryFilters(topic: "agents", kind: "video", vendor: "Anthropic")
        XCTAssertEqual(f.arguments(), ["--topic", "agents", "--kind", "video", "--vendor", "Anthropic"])
    }

    func testValuesWithSpacesStayOneArgument() {
        let f = LibraryFilters(tool: "Claude Code")
        XCTAssertEqual(f.arguments(), ["--tool", "Claude Code"])
    }

    func testEmptyValueClearsAndDecodesTolerantly() throws {
        var f = LibraryFilters(tag: "a")
        f["tag"] = ""
        XCTAssertNil(f.tag)
        let back = try JSONDecoder().decode(LibraryFilters.self, from: Data(#"{"topic":"x","kind":5,"future":1}"#.utf8))
        XCTAssertEqual(back, LibraryFilters(topic: "x"))
    }

    func testWordsAndQuestionsStartingWithADashStayWords() {
        XCTAssertEqual(LibraryArguments.search(words: ["-foo"], filters: LibraryFilters()), ["search", "--limit", "50", "--json", "--", "-foo"])
        XCTAssertEqual(LibraryArguments.ask(question: "--save me", save: true), ["ask", "--save", "--json", "--", "--save me"])
    }

    func testSearchAndListArguments() {
        XCTAssertEqual(LibraryArguments.search(words: ["a", "b"], filters: LibraryFilters(kind: "video")),
                       ["search", "--kind", "video", "--limit", "50", "--json", "--", "a", "b"])
        XCTAssertEqual(LibraryArguments.list(filters: LibraryFilters()), ["list", "--limit", "200", "--json"])
        XCTAssertEqual(LibraryArguments.timeout(for: ["ask", "q"]), 330)
        XCTAssertEqual(LibraryArguments.timeout(for: ["search"]), 15)
    }
}
