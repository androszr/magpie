import XCTest
@testable import MagpieCore

final class FacetVisibilityTests: XCTestCase {
    private func items(_ n: Int) -> [Facet] { (1...n).map { Facet(value: "v\($0)", label: "v\($0)", count: 100 - $0) } }

    func testTopEightByCountTiesAlphabetical() {
        var all = items(30)
        all[7] = Facet(value: "zeta", label: "zeta", count: 90)    // rank 8 candidate
        all[8] = Facet(value: "alpha", label: "alpha", count: 90)
        all[9] = Facet(value: "mid", label: "mid", count: 90)
        let s = FacetVisibility.slice(all, selected: [], expanded: false)
        XCTAssertEqual(s.shown.count, 8)
        XCTAssertEqual(s.hiddenCount, 22)
        XCTAssertEqual(s.shown.last?.value, "alpha")
        XCTAssertFalse(s.shown.contains { $0.value == "zeta" })
    }

    func testSelectedOutsideTopEightStaysVisible() {
        let s = FacetVisibility.slice(items(30), selected: ["v25"], expanded: false)
        XCTAssertEqual(s.shown.count, 9)
        XCTAssertTrue(s.shown.contains { $0.value == "v25" })
        XCTAssertEqual(s.hiddenCount, 21)
    }

    func testSelectedMissingFromItemsShownWithZero() {
        let s = FacetVisibility.slice(items(3), selected: ["gone"], expanded: false)
        XCTAssertEqual(s.shown.last, Facet(value: "gone", label: "gone", count: 0))
        XCTAssertEqual(s.hiddenCount, 0)
    }

    func testExpandedShowsAll() {
        let s = FacetVisibility.slice(items(30), selected: [], expanded: true)
        XCTAssertEqual(s.shown.count, 30)
        XCTAssertEqual(s.hiddenCount, 0)
    }

    func testEightOrFewerHasNothingHidden() {
        let s = FacetVisibility.slice(items(8), selected: [], expanded: false)
        XCTAssertEqual(s.shown.count, 8)
        XCTAssertEqual(s.hiddenCount, 0)
    }
}
