import XCTest
@testable import MagpieCore

final class JobHistoryTests: XCTestCase {
    private func history() -> JobHistory { JobHistory(url: tempDir().appendingPathComponent("app-history.json")) }
    private func date(_ i: Int) -> Date { Date(timeIntervalSince1970: 1_700_000_000 + TimeInterval(i)) }

    func testRoundTrip() {
        let h = history()
        var a = Job(input: "https://a.b/1", inputKind: .link, createdAt: date(1))
        a.state = .succeeded(notePath: "/n.md", kind: "article", warnings: ["w"])
        a.title = "T"
        a.finishedAt = date(5)
        let b = Job(input: "/v.mp4", inputKind: .file, createdAt: date(2))
        h.save([b, a])
        var loaded = h.load()
        XCTAssertEqual(loaded.count, 2)
        XCTAssertEqual(loaded.first(where: { $0.id == a.id }), a)
        // the queued one comes back interrupted
        loaded = loaded.filter { $0.id == b.id }
        XCTAssertEqual(loaded.first?.state, .failed(reason: .interrupted))
    }

    func testOldFileLoadsWithDefaults() throws {
        let h = history()
        try FileManager.default.copyItem(at: Fixture.url("history-old.json"), to: h.url)
        let jobs = h.load()
        XCTAssertEqual(jobs.count, 2)
        XCTAssertEqual(jobs[0].state, .failed(reason: .unknown))
        XCTAssertNil(jobs[0].finishedAt)
        XCTAssertNil(jobs[0].title)
        XCTAssertNil(jobs[0].latestStage)
        XCTAssertEqual(jobs[1].createdAt, .distantPast)
        XCTAssertEqual(jobs[1].inputKind, .link)
        XCTAssertEqual(jobs[1].state, .succeeded(notePath: "/tmp/n.md", kind: "article", warnings: []))
    }

    func testCorruptFileLoadsEmpty() throws {
        let h = history()
        try Data("{not json".utf8).write(to: h.url)
        XCTAssertEqual(h.load(), [])
        try Data("[1,2,3]".utf8).write(to: h.url)
        XCTAssertEqual(h.load(), [])
    }

    func testKnowledgeBaseIdRoundTripsAndAnOldEntryHasNone() throws {
        let h = history()
        var a = Job(input: "https://a.b/1", inputKind: .link, createdAt: date(1), kbId: "cooking")
        a.state = .succeeded(notePath: "/n.md", kind: "article", warnings: [])
        h.save([a])
        XCTAssertEqual(h.load().first?.kbId, "cooking")
        let old = try JSONDecoder().decode(Job.self, from: Data(#"{"input": "https://a.b", "state": {"type": "cancelled"}}"#.utf8))
        XCTAssertNil(old.kbId)
        let encoded = try JSONEncoder().encode(Job(input: "x", inputKind: .link))
        XCTAssertFalse(String(decoding: encoded, as: UTF8.self).contains("kbId"))
    }

    func testMissingFileLoadsEmpty() {
        XCTAssertEqual(history().load(), [])
    }

    func testRunningJobLoadsAsInterrupted() {
        let h = history()
        var j = Job(input: "https://a.b", inputKind: .link, createdAt: date(1))
        j.state = .running
        h.save([j])
        XCTAssertEqual(h.load().first?.state, .failed(reason: .interrupted))
    }

    func testCapAtTenNewest() {
        let h = history()
        let jobs = (0..<12).map { Job(input: "https://a.b/\($0)", inputKind: .link, createdAt: date($0)) }
        h.save(jobs.shuffled())
        let loaded = h.load()
        XCTAssertEqual(loaded.count, 10)
        XCTAssertEqual(Set(loaded.map { $0.input }), Set((2..<12).map { "https://a.b/\($0)" }))
    }

    func testEnvOverridesDefaultPath() {
        let url = JobHistory.defaultURL(environment: ["MAGPIE_APP_HISTORY": "/tmp/x/h.json"])
        XCTAssertEqual(url.path, "/tmp/x/h.json")
        XCTAssertTrue(JobHistory.defaultURL(environment: [:]).path.hasSuffix("Magpie/app-history.json"))
    }
}
