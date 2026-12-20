import XCTest
@testable import MagpieCore

final class AskHistoryTests: XCTestCase {
    private func file() -> AskHistory { AskHistory(url: tempDir().appendingPathComponent("ask-history.json")) }

    private func answer(_ text: String = "Hello") throws -> AnswerResponse {
        try JSONDecoder().decode(AnswerResponse.self, from: Data(
            "{\"status\":\"ok\",\"paragraphs\":[{\"text\":\"\(text)\",\"sources\":[1]}],\"sources\":[{\"n\":1,\"title\":\"T\",\"path\":\"/kb/a.md\",\"label\":\"L\"}]}".utf8))
    }

    private func entry(_ q: String, at t: TimeInterval, kind: AskHistoryKind = .ask) throws -> AskHistoryEntry {
        AskHistoryEntry(kind: kind, question: q, askedAt: Date(timeIntervalSince1970: t), answer: try answer())
    }

    func testRoundTripKeepsEveryField() throws {
        let h = file()
        let e = AskHistoryEntry(kind: .topic, question: "", topic: "agents", since: "2027-01-01",
                                askedAt: Date(timeIntervalSince1970: 1_800_000_000), answer: try answer("a < b"))
        XCTAssertTrue(h.save([e]))
        XCTAssertEqual(h.load(), [e])
    }

    func testNewestFirstAndCapKeeps200Newest() throws {
        let h = file()
        let all = try (0..<205).map { try entry("q\($0)", at: 1_800_000_000 + Double($0)) }
        XCTAssertTrue(h.save(all))
        let loaded = h.load()
        XCTAssertEqual(loaded.count, 200)
        XCTAssertEqual(loaded.first?.question, "q204")
        XCTAssertEqual(loaded.last?.question, "q5")
    }

    func testMissingFileLoadsEmpty() { XCTAssertEqual(file().load(), []) }

    func testCorruptFileLoadsEmptyAndIsNotRewrittenOnRead() throws {
        let h = file()
        try FileManager.default.createDirectory(at: h.url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let junk = Data("{not json".utf8)
        try junk.write(to: h.url)
        XCTAssertEqual(h.load(), [])
        XCTAssertEqual(try Data(contentsOf: h.url), junk)
    }

    private func write(_ h: AskHistory, _ json: String) throws {
        try FileManager.default.createDirectory(at: h.url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data(json.utf8).write(to: h.url)
    }

    func testOldEntryWithMissingKeysLoadsWithDefaults() throws {
        let h = file()
        try write(h, "{\"schema\":1,\"entries\":[{\"question\":\"old\",\"answer\":{\"status\":\"ok\"}}]}")
        let e = try XCTUnwrap(h.load().first)
        XCTAssertEqual(e.question, "old"); XCTAssertEqual(e.kind, .ask)
        XCTAssertEqual(e.askedAt, .distantPast); XCTAssertEqual(e.answer.status, "ok")
        XCTAssertNil(e.topic)
    }

    func testBadEntryIsSkippedOthersLoad() throws {
        let h = file()
        try write(h, "{\"schema\":1,\"entries\":[42,\"x\",{\"question\":\"good\",\"answer\":{}}]}")
        XCTAssertEqual(h.load().map(\.question), ["good"])
    }

    func testUnknownKeysSurviveASave() throws {
        let h = file()
        try write(h, "{\"schema\":1,\"entries\":[{\"question\":\"q\",\"pinned\":true,\"answer\":{}}]}")
        XCTAssertTrue(h.save(h.load()))
        let raw = String(decoding: try Data(contentsOf: h.url), as: UTF8.self)
        XCTAssertTrue(raw.contains("\"pinned\" : true"), raw)
    }

    func testUnknownKindIsKeptAndCannotBeAskedAgain() throws {
        let h = file()
        try write(h, "{\"schema\":1,\"entries\":[{\"kind\":\"future_kind\",\"question\":\"q\",\"answer\":{}}]}")
        let e = try XCTUnwrap(h.load().first)
        XCTAssertEqual(e.title, "Earlier question")
        XCTAssertFalse(e.canAskAgain)
        XCTAssertNil(e.digestMode)
        XCTAssertTrue(h.save([e]))
        XCTAssertEqual(h.load().first?.kind.rawValue, "future_kind")
    }

    func testFileIsOwnerOnly() throws {
        let h = file()
        XCTAssertTrue(h.save([try entry("q", at: 1)]))
        let perms = try FileManager.default.attributesOfItem(atPath: h.url.path)[.posixPermissions] as? NSNumber
        XCTAssertEqual(perms?.intValue, 0o600)
    }

    func testTitlesPerKind() throws {
        func title(_ k: AskHistoryKind, topic: String? = nil, since: String? = nil, q: String = "") throws -> String {
            AskHistoryEntry(kind: k, question: q, topic: topic, since: since, askedAt: .distantPast, answer: try answer()).title
        }
        XCTAssertEqual(try title(.ask, q: "Why?"), "Why?")
        XCTAssertEqual(try title(.topic, topic: "agents"), "Digest: agents")
        XCTAssertEqual(try title(.thisMonth, since: "2027-01-01"), "Digest: since 2027-01-01")
        XCTAssertEqual(try title(.baseline), "Digest: against where we are today")
        XCTAssertEqual(try title(.disagreements), "Digest: disagreements")
    }

    func testDefaultURLHonoursTheEnvironment() {
        XCTAssertEqual(AskHistory.defaultURL(environment: ["MAGPIE_ASK_HISTORY": "/tmp/x.json"]).path, "/tmp/x.json")
        XCTAssertTrue(AskHistory.defaultURL(environment: [:]).path.hasSuffix("Magpie/ask-history.json"))
    }
}
