import XCTest
@testable import MagpieCore

final class ProcessTreeTests: XCTestCase {
    private final class Box: @unchecked Sendable {
        let lock = NSLock()
        var lines: [String] = []
        var exited = false
        func add(_ s: String) { lock.lock(); lines.append(s); lock.unlock() }
        var snapshot: [String] { lock.lock(); defer { lock.unlock() }; return lines }
    }

    private func gone(_ pid: pid_t) -> Bool { kill(pid, 0) == -1 && errno == ESRCH }

    func testCancelStopsTheChildAndItsGrandchild() throws {
        let dir = tempDir()
        let script = dir.appendingPathComponent("slow-magpie.sh")
        try FileManager.default.copyItem(at: Fixture.url("slow-magpie.sh"), to: script)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: script.path)
        let runner = ProcessPipelineRunner(environment: ["MAGPIE_BIN": script.path, "PATH": "/usr/bin:/bin"])
        let box = Box()
        let exit = expectation(description: "exit")
        let handle = try runner.launch(input: "https://example.com/a", onEvent: { event in
            if case .progress(_, let message) = event { box.add(message) }
        }, onExit: { _, _, _ in exit.fulfill() })

        let deadline = Date().addingTimeInterval(10)
        while box.snapshot.count < 2, Date() < deadline { usleep(50_000) }
        let words = (box.snapshot.last ?? "").split(separator: " ")
        let grandchild = pid_t(words.last.flatMap { Int($0) } ?? 0)
        XCTAssertGreaterThan(grandchild, 1, "the fixture should have printed its helper's pid: \(box.snapshot)")
        XCTAssertFalse(gone(grandchild))

        handle.terminate()
        wait(for: [exit], timeout: 7)
        let end = Date().addingTimeInterval(7)
        while !gone(grandchild), Date() < end { usleep(50_000) }
        XCTAssertTrue(gone(grandchild), "the helper must die with the run")
    }
}
