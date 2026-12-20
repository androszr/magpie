import XCTest
@testable import MagpieCore

final class LibraryCommandTests: XCTestCase {
    private func runner(mode: String, extra: [String: String] = [:]) throws -> ProcessLibraryRunner {
        let dir = tempDir()
        let script = dir.appendingPathComponent("bin").appendingPathComponent("fake-library.sh")
        try FileManager.default.createDirectory(at: script.deletingLastPathComponent(), withIntermediateDirectories: true)
        try FileManager.default.copyItem(at: Fixture.url("fake-library.sh"), to: script)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: script.path)
        var env = ["MAGPIE_BIN": script.path, "FAKE_LIBRARY_MODE": mode, "PATH": "/usr/bin:/bin"]
        for (k, v) in extra { env[k] = v }
        return ProcessLibraryRunner(environment: env, defaults: UserDefaults(suiteName: "library-tests-\(UUID().uuidString)")!, infoPlistPath: nil)
    }

    func testStdoutIsCollectedWhole() async throws {
        let out = try await runner(mode: "big").run(["list", "--json"])
        XCTAssertEqual(out.exitCode, 0)
        XCTAssertEqual(out.stdout.count, 300_000)
    }

    func testArgumentsArriveAsSeparateArguments() async throws {
        let out = try await runner(mode: "echo").run(["search", "two words", "--json"])
        let reply = try XCTUnwrap(JSONSerialization.jsonObject(with: out.stdout) as? [String: Any])
        XCTAssertEqual(reply["args"] as? [String], ["search", "two words", "--json"])
    }

    func testExitOneWithJsonIsNotAnError() async throws {
        let out = try await runner(mode: "none").run(["search", "zzz", "--json"])
        XCTAssertEqual(out.exitCode, 1)
        XCTAssertNotNil(LibraryJSON.decode(SearchResponse.self, from: out.stdout))
    }

    func testCancellationTerminatesChildAndGrandchild() async throws {
        let pidFile = tempDir().appendingPathComponent("pid").path
        let r = try runner(mode: "slow", extra: ["FAKE_LIBRARY_PIDFILE": pidFile])
        let task = Task { try await r.run(["ask", "q", "--json"]) }
        var grandchild: pid_t = 0
        for _ in 0..<100 {
            if let s = try? String(contentsOfFile: pidFile, encoding: .utf8), let p = pid_t(s.trimmingCharacters(in: .whitespacesAndNewlines)) { grandchild = p; break }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertGreaterThan(grandchild, 1)
        XCTAssertEqual(kill(grandchild, 0), 0)
        task.cancel()
        do { _ = try await task.value; XCTFail("should have been cancelled") } catch is CancellationError {}
        var dead = false
        for _ in 0..<60 {
            if kill(grandchild, 0) != 0 { dead = true; break }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTAssertTrue(dead, "the grandchild is still running")
    }

    func testMissingCommandThrowsPipelineMissing() async throws {
        let r = ProcessLibraryRunner(environment: ["MAGPIE_BIN": "/nonexistent/bin/magpie"],
                                     defaults: UserDefaults(suiteName: "library-tests-\(UUID().uuidString)")!, infoPlistPath: nil)
        do { _ = try await r.run(["list"]); XCTFail("should throw") } catch let e as LibraryError { XCTAssertEqual(e, .pipelineMissing) }
    }

    private final class Sent: @unchecked Sendable {
        private let lock = NSLock()
        private var _signals: [String] = []
        func add(_ p: pid_t, _ sig: Int32) { lock.withLock { _signals.append("\(p):\(sig)") } }
        var signals: [String] { lock.withLock { _signals } }
    }

    func testNothingIsSignalledAfterTheCommandIsReaped() {
        let sent = Sent()
        let c = LibraryProcessControl(terminate: { sent.add($0, 15) }, signalGroup: { sent.add($0, $1) }, alive: { _ in true })
        XCTAssertFalse(c.setPid(4242))
        c.finish()
        c.timeout(); c.cancel()
        XCTAssertFalse(c.quitTerm())
        c.quitKill()
        XCTAssertTrue(sent.signals.isEmpty)
        XCTAssertFalse(c.timedOut)
    }

    func testAFastCommandIsNeverSignalledLate() async throws {
        let r = try runner(mode: "echo")
        _ = try await r.run(["list", "--json"])
        r.terminateAllForQuit()   // nothing live: a no-op, not a signal to a reused pid
    }

    func testQuitTermsEveryGroupFirstThenKillsOnlySurvivors() {
        let sent = Sent()
        let stubborn: pid_t = 4243
        let a = LibraryProcessControl(signalGroup: { sent.add($0, $1) }, alive: { _ in false })
        let b = LibraryProcessControl(signalGroup: { sent.add($0, $1) }, alive: { $0 == stubborn })
        _ = a.setPid(4242); _ = b.setPid(stubborn)
        XCTAssertTrue(a.quitTerm()); XCTAssertTrue(b.quitTerm())
        a.quitKill(); b.quitKill()
        XCTAssertEqual(sent.signals, ["4242:15", "4243:15", "4243:9"])
    }

    func testQuitTerminatesTwoRealCommandsAtOnce() async throws {
        let dir = tempDir()
        let r1 = try runner(mode: "slow", extra: ["FAKE_LIBRARY_PIDFILE": dir.appendingPathComponent("p1").path])
        let t1 = Task { try await r1.run(["ask", "q", "--json"]) }
        let t2 = Task { try await r1.run(["ask", "r", "--json"]) }
        try await Task.sleep(nanoseconds: 700_000_000)
        let start = Date()
        r1.terminateAllForQuit()
        XCTAssertLessThan(Date().timeIntervalSince(start), 3.0)
        _ = try? await t1.value; _ = try? await t2.value
    }

    func testEveryBuilderPutsTheBaseRightAfterTheCommandWord() {
        let f = LibraryFilters(kind: ["video"])
        let all: [[String]] = [
            LibraryArguments.search(words: ["-a"], filters: f, base: "cooking"),
            LibraryArguments.list(filters: f, offset: 200, base: "cooking"),
            LibraryArguments.facets(base: "cooking"),
            LibraryArguments.related(path: "/k/notes/a.md", base: "cooking"),
            LibraryArguments.ask(question: "--q", save: true, base: "cooking"),
            LibraryArguments.digest(.topic("recipes"), since: "2026-12-01", save: false, base: "cooking"),
        ]
        for a in all {
            XCTAssertEqual(a[1], "--base=cooking", "\(a)")
            if let dash = a.firstIndex(of: "--") { XCTAssertGreaterThan(dash, 1) }
        }
        XCTAssertEqual(LibraryArguments.facets(base: nil), LibraryArguments.facets)
        XCTAssertEqual(LibraryArguments.ask(question: "q", save: false), ["ask", "--json", "--", "q"])
    }

    func testDashLeadingWordArrivesAsAWord() async throws {
        let out = try await runner(mode: "echo").run(LibraryArguments.search(words: ["-foo"], filters: LibraryFilters()))
        let reply = try XCTUnwrap(JSONSerialization.jsonObject(with: out.stdout) as? [String: Any])
        XCTAssertEqual((reply["args"] as? [String])?.suffix(2), ["--", "-foo"])
    }

    func testArchiveArgumentsAndTimeout() {
        XCTAssertEqual(LibraryArguments.archive(path: "/k/notes/a.md", keep: "/k/notes/b.md"),
                       ["archive", "--keep", "/k/notes/b.md", "--json", "--", "/k/notes/a.md"])
        XCTAssertEqual(LibraryArguments.timeout(for: ["archive", "x"]), 120)
        XCTAssertEqual(LibraryArguments.timeout(for: ["related", "x"]), 15)
        XCTAssertEqual(LibraryArguments.timeout(for: ["ask", "x"]), 330)
    }
}
