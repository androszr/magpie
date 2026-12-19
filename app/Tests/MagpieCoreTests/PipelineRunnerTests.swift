import XCTest
@testable import MagpieCore

final class PipelineRunnerTests: XCTestCase {
    private final class Box: @unchecked Sendable {
        let lock = NSLock()
        var events: [PipelineEvent] = []
        var exit: (Int32, Bool, String)?
        func add(_ e: PipelineEvent) { lock.lock(); events.append(e); lock.unlock() }
    }

    private func makeScript() throws -> String {
        let dir = tempDir()
        let dest = dir.appendingPathComponent("fake-magpie.sh")
        try FileManager.default.copyItem(at: Fixture.url("fake-magpie.sh"), to: dest)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: dest.path)
        return dest.path
    }

    private func run(mode: String, input: String = "https://example.com/a", base: String? = nil,
                     timeout: TimeInterval = 10) throws -> (Job, Box) {
        let script = try makeScript()
        let runner = ProcessPipelineRunner(environment: [
            "MAGPIE_BIN": script, "FAKE_MAGPIE_MODE": mode, "FAKE_MAGPIE_NOTE": "/kb/notes/fake.md", "PATH": "/usr/bin:/bin",
        ])
        let box = Box()
        let done = expectation(description: "exit")
        _ = try runner.launch(input: input, base: base, onEvent: { box.add($0) }, onExit: { code, sig, tail in
            box.lock.lock(); box.exit = (code, sig, tail); box.lock.unlock()
            done.fulfill()
        })
        wait(for: [done], timeout: timeout)
        var job = Job(input: input, inputKind: .link)
        box.lock.lock(); defer { box.lock.unlock() }
        for e in box.events { job = job.applying(e) }
        job = job.finishing(exitCode: box.exit!.0, terminatedBySignal: box.exit!.1)
        return (job, box)
    }

    func testOkRunSucceedsAndPathIsExtended() throws {
        let (job, box) = try run(mode: "ok")
        XCTAssertEqual(job.state, .succeeded(notePath: "/kb/notes/fake.md", kind: "article", warnings: []))
        XCTAssertEqual(job.title, "Fake title")
        let messages = box.events.compactMap { e -> String? in if case .progress(_, let m) = e { return m } else { return nil } }
        XCTAssertTrue(messages.contains(where: { $0.contains("/opt/homebrew/bin: yes") }), "\(messages)")
        XCTAssertTrue(box.exit!.2.contains("junk on stderr"))
    }

    func testKnowledgeBaseIsPassedOnlyWhenGiven() throws {
        func argv(_ box: Box) -> String? {
            box.events.compactMap { e -> String? in
                if case .progress(_, let m) = e, m.hasPrefix("argv: ") { return String(m.dropFirst(6)) } else { return nil }
            }.first
        }
        let (_, with) = try run(mode: "ok", base: "cooking")
        XCTAssertEqual(argv(with), "ingest https://example.com/a --json --base=cooking")
        let (_, without) = try run(mode: "ok")
        XCTAssertEqual(argv(without), "ingest https://example.com/a --json")
        XCTAssertEqual(ingestArguments(input: "x", base: nil), ["ingest", "x", "--json"])
    }

    func testFailRunShowsReason() throws {
        let (job, _) = try run(mode: "fail")
        XCTAssertEqual(job.state, .failed(reason: .pipeline("fetch_failed")))
    }

    func testNoResultRun() throws {
        let (job, _) = try run(mode: "noresult")
        XCTAssertEqual(job.state, .failed(reason: .noResult))
    }

    func testChattyStderrDoesNotDeadlock() throws {
        let (job, box) = try run(mode: "crash", timeout: 10)
        XCTAssertEqual(job.state, .failed(reason: .noResult))
        XCTAssertLessThanOrEqual(box.exit!.2.utf8.count, 4096)
    }

    func testMissingCommandThrowsBeforeLaunch() {
        let runner = ProcessPipelineRunner(environment: ["MAGPIE_BIN": "/nonexistent/bin/magpie"])
        XCTAssertThrowsError(try runner.launch(input: "https://a.b", onEvent: { _ in }, onExit: { _, _, _ in })) {
            XCTAssertEqual($0 as? PipelineError, .pipelineMissing)
        }
    }

    func testBadUsageExitIsReported() throws {
        // A script that insists on different argv exits 2: simulate with a shell that always does.
        let dir = tempDir()
        let path = dir.appendingPathComponent("magpie")
        try "#!/bin/sh\necho usage >&2\nexit 2\n".write(to: path, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: path.path)
        let runner = ProcessPipelineRunner(environment: ["MAGPIE_BIN": path.path])
        let done = expectation(description: "exit")
        var code: Int32 = -1
        _ = try runner.launch(input: "x", onEvent: { _ in }, onExit: { c, _, _ in code = c; done.fulfill() })
        wait(for: [done], timeout: 10)
        XCTAssertEqual(code, 2)
    }
}
