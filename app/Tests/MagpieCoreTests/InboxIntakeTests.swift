import XCTest
@testable import MagpieCore

final class InboxIntakeTests: XCTestCase {
    private func write(_ dir: URL, _ name: String, _ text: String) {
        try! Data(text.utf8).write(to: dir.appendingPathComponent(name))
    }

    private func entry(_ input: String, _ created: String) -> String {
        #"{"schema":1,"input":"\#(input)","source":"dark-army","created_at":"\#(created)"}"#
    }

    func testDefaultFolder() {
        XCTAssertEqual(InboxIntake.defaultFolder(environment: ["MAGPIE_INBOX": "/x/in"]).path, "/x/in")
        XCTAssertEqual(InboxIntake.defaultFolder(environment: ["MAGPIE_SETTINGS": "/s/settings.json"]).path, "/s/inbox")
        XCTAssertTrue(InboxIntake.defaultFolder(environment: [:]).path
            .hasSuffix("Library/Application Support/Magpie/inbox"))
    }

    func testDecodesOldestFirstThenByName() {
        let dir = tempDir()
        write(dir, "c.json", entry("https://example.com/3", "2026-12-19T10:00:02Z"))
        write(dir, "b.json", entry("https://example.com/2", "2026-12-19T10:00:01Z"))
        write(dir, "a.json", entry("https://example.com/1", "2026-12-19T10:00:01Z"))
        let pass = InboxIntake.scan(folder: dir)
        XCTAssertEqual(pass.entries.map(\.input), ["https://example.com/1", "https://example.com/2", "https://example.com/3"])
        XCTAssertEqual(pass.entries.first?.source, "dark-army")
        XCTAssertEqual(pass.entries.first?.fileURL.lastPathComponent, "a.json")
        XCTAssertEqual(pass.unreadable, [])
    }

    func testReadsTheNamedBaseAndIgnoresAMalformedOne() {
        let dir = tempDir()
        write(dir, "a.json", #"{"input":"https://example.com/1","kb":"cooking","created_at":"2026-12-19T10:00:01Z"}"#)
        write(dir, "b.json", #"{"input":"https://example.com/2","kb":"../x","created_at":"2026-12-19T10:00:02Z"}"#)
        write(dir, "c.json", entry("https://example.com/3", "2026-12-19T10:00:03Z"))
        XCTAssertEqual(InboxIntake.scan(folder: dir).entries.map(\.kbId), ["cooking", nil, nil])
    }

    func testIgnoresTmpNonJsonAndFoldersAndDiscardsOversizedAndBroken() {
        let dir = tempDir()
        write(dir, ".tmp-x.json", entry("https://example.com/tmp", "2026-12-19T10:00:00Z"))
        write(dir, "notes.txt", "hello")
        try! FileManager.default.createDirectory(at: dir.appendingPathComponent("sub.json"), withIntermediateDirectories: true)
        write(dir, "big.json", #"{"input":"https://example.com/big","pad":""# + String(repeating: "x", count: 17_000) + #""}"#)
        write(dir, "broken.json", "{not json")
        write(dir, "noinput.json", #"{"schema":1,"source":"dark-army"}"#)
        write(dir, "ok.json", entry("https://example.com/ok", "2026-12-19T10:00:00Z"))
        let pass = InboxIntake.scan(folder: dir)
        XCTAssertEqual(pass.entries.map(\.input), ["https://example.com/ok"])
        XCTAssertEqual(pass.unreadable.map(\.lastPathComponent), ["big.json", "broken.json", "noinput.json"])
    }

    func testToleratesMissingKeys() {
        let dir = tempDir()
        write(dir, "z.json", #"{"input":" https://example.com/a ","future":true}"#)
        let pass = InboxIntake.scan(folder: dir)
        XCTAssertEqual(pass.entries.count, 1)
        XCTAssertEqual(pass.entries[0].input, "https://example.com/a")
        XCTAssertEqual(pass.entries[0].source, "unknown")
        XCTAssertNil(pass.entries[0].createdAt)
    }

    func testCapsEachPass() {
        let dir = tempDir()
        for i in 0..<(InboxIntake.perPass + 5) {
            write(dir, String(format: "%03d.json", i), entry("https://example.com/\(i)", "2026-12-19T10:00:00Z"))
        }
        let pass = InboxIntake.scan(folder: dir)
        XCTAssertEqual(pass.entries.count, InboxIntake.perPass)
        XCTAssertEqual(pass.entries.first?.fileURL.lastPathComponent, "000.json")
    }

    func testMissingFolderIsEmpty() {
        let pass = InboxIntake.scan(folder: tempDir().appendingPathComponent("none"))
        XCTAssertEqual(pass, InboxPass(entries: [], unreadable: []))
    }

    func testDrainFeedsThenDeletesEverythingItRead() {
        let dir = tempDir()
        write(dir, "a.json", entry("https://example.com/a", "2026-12-19T10:00:00Z"))
        write(dir, "b.json", "garbage")
        write(dir, ".tmp-c.json", "in progress")
        var fed: [String] = []
        let result = InboxIntake.drain(folder: dir) { fed.append($0.input) }
        XCTAssertEqual(fed, ["https://example.com/a"])
        XCTAssertEqual(result.fed, 1)
        XCTAssertEqual(result.discarded, 1)
        let left = try! FileManager.default.contentsOfDirectory(atPath: dir.path)
        XCTAssertEqual(left, [".tmp-c.json"])
    }
}

@MainActor
final class EnqueueExternalTests: XCTestCase {
    private let launcher = FakeLauncher()

    private func makeStore() -> JobsStore {
        JobsStore(launcher: launcher, history: JobHistory(url: tempDir().appendingPathComponent("h.json")),
                  opener: FakeOpener(), fileExists: { _ in true })
    }

    func testQueuesALinkAndStartsIt() {
        let s = makeStore()
        XCTAssertTrue(s.enqueueExternal(" https://example.com/a ", source: "dark-army"))
        XCTAssertEqual(s.jobs.map(\.input), ["https://example.com/a"])
        XCTAssertEqual(launcher.launches.map(\.input), ["https://example.com/a"])
    }

    func testLeavesTheDraftAlone() {
        let s = makeStore()
        s.draft = "https://typed.example"
        XCTAssertTrue(s.enqueueExternal("https://example.com/a", source: "dark-army"))
        XCTAssertEqual(s.draft, "https://typed.example")
    }

    func testDuplicateIsNotQueuedTwice() {
        let s = makeStore()
        XCTAssertTrue(s.enqueueExternal("https://example.com/a", source: "dark-army"))
        XCTAssertTrue(s.enqueueExternal("https://example.com/a", source: "dark-army"))
        XCTAssertEqual(s.jobs.count, 1)
        XCTAssertEqual(launcher.launches.count, 1)
    }

    func testAnInboxLinkTakesTheBaseItNamesElseTheCurrentOne() {
        let s = makeStore()
        s.applyBases(KnowledgeBaseList.decode(Fixture.data("kb-list.json")))  // current: cooking
        XCTAssertTrue(s.enqueueExternal("https://example.com/a", source: "dark-army"))
        XCTAssertTrue(s.enqueueExternal("https://example.com/b", source: "dark-army", kbId: "ai-corporate"))
        XCTAssertEqual(s.jobs.first { $0.input.hasSuffix("/a") }?.kbId, "cooking")
        XCTAssertEqual(s.jobs.first { $0.input.hasSuffix("/b") }?.kbId, "ai-corporate")
        XCTAssertEqual(launcher.launches[0].base, "cooking")
    }

    func testAnInboxLinkIsADuplicateOfTheSamePastedLinkInTheSameBase() {
        let s = makeStore()
        s.applyBases(KnowledgeBaseList.decode(Fixture.data("kb-list.json")))
        s.draft = "https://example.com/a"; s.ingest()
        XCTAssertTrue(s.enqueueExternal("https://example.com/a", source: "dark-army"))
        XCTAssertEqual(s.jobs.count, 1)
    }

    func testBeforeTheListIsLoadedAnInboxLinkNamesNoBase() {
        let s = makeStore()
        XCTAssertTrue(s.enqueueExternal("https://example.com/a", source: "dark-army"))
        XCTAssertNil(s.jobs[0].kbId)
        XCTAssertNil(launcher.launches[0].base)
    }

    func testRefusesNonLinksAndFiles() {
        let s = makeStore()
        XCTAssertFalse(s.enqueueExternal("just words", source: "dark-army"))
        XCTAssertFalse(s.enqueueExternal("/Users/x/clip.mp4", source: "dark-army"))
        XCTAssertFalse(s.enqueueExternal("file:///Users/x/clip.mp4", source: "dark-army"))
        XCTAssertFalse(s.enqueueExternal("javascript:alert(1)", source: "dark-army"))
        XCTAssertTrue(s.jobs.isEmpty)
    }

    func testAnalyticsSourceKeepsOnlyTheInboxShape() {
        XCTAssertEqual(JobsStore.analyticsSource("dark-army"), "dark-army")
        XCTAssertEqual(JobsStore.analyticsSource("Some Text"), "other")
        XCTAssertEqual(JobsStore.analyticsSource(""), "other")
    }
}
