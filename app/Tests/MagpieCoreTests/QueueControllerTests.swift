import XCTest
@testable import MagpieCore

final class RecordingNotifier: Notifier {
    var posts: [(title: String, body: String, notePath: String?)] = []
    func post(title: String, body: String, notePath: String?) { posts.append((title, body, notePath)) }
}

final class RecordingOpener: NoteOpening {
    var opened: [String] = []
    func open(path: String) { opened.append(path) }
}

/// The store is the controller: it owns the queue and carries out its effects.
@MainActor
final class QueueControllerTests: XCTestCase {
    private var launcher = FakeLauncher()
    private var opener = RecordingOpener()
    private var notifier = RecordingNotifier()
    private var history = JobHistory(url: tempDir().appendingPathComponent("h.json"))
    private var existing: Set<String> = ["/kb/n.md", "/kb"]

    private func makeStore(maxParallel: Int = 2) -> JobsStore {
        JobsStore(launcher: launcher, history: history, opener: opener, notifier: notifier,
                  maxParallel: maxParallel, fileExists: { [existing] in existing.contains($0) })
    }

    private func send(_ s: JobsStore, _ n: Int) {
        s.draft = "https://example.com/\(n)"
        s.ingest()
    }

    private func okResult() -> PipelineEvent {
        .result(PipelineResult(status: "ok", notePath: "/kb/n.md", title: "Open models", kind: "article", warnings: [], error: nil))
    }

    func testThreeEnqueuesAtTwoLaunchTwo() {
        let s = makeStore()
        (1...3).forEach { send(s, $0) }
        XCTAssertEqual(launcher.launches.count, 2)
        XCTAssertEqual(s.runningCount, 2)
        XCTAssertEqual(s.queuedCount, 1)
        launcher.launches[0].onExit(0, false, "")
        XCTAssertEqual(launcher.launches.count, 3)
    }

    func testOkResultPostsOnceAndOpensOnlyWhenSwitchedOn() {
        let s = makeStore()
        send(s, 1)
        launcher.launches[0].onEvent(okResult())
        launcher.launches[0].onExit(0, false, "")
        XCTAssertEqual(notifier.posts.count, 1)
        XCTAssertEqual(notifier.posts[0].title, "Filed: Open models")
        XCTAssertEqual(notifier.posts[0].notePath, "/kb/n.md")
        XCTAssertEqual(opener.opened, [])

        s.applySettings(MagpieSettings(openWhenDone: true))
        send(s, 2)
        launcher.launches[1].onEvent(okResult())
        XCTAssertEqual(opener.opened, ["/kb/n.md"])
        XCTAssertEqual(notifier.posts.count, 2)
    }

    func testFailurePostsOneNoticeWithThePlainReason() {
        let s = makeStore()
        send(s, 1)
        launcher.launches[0].onEvent(.result(PipelineResult(status: "failed", notePath: nil, title: nil, kind: nil, warnings: [], error: "download_refused")))
        launcher.launches[0].onExit(1, false, "")
        XCTAssertEqual(notifier.posts.count, 1)
        XCTAssertEqual(notifier.posts[0].title, "Couldn't file this link")
        XCTAssertEqual(notifier.posts[0].body, failureText("download_refused"))
    }

    func testCancelPostsNothingAndStopsTheProcess() {
        let s = makeStore()
        send(s, 1)
        s.cancel(s.jobs[0])
        XCTAssertEqual(launcher.terminated, 1)
        launcher.launches[0].onEvent(.result(PipelineResult(status: "failed", notePath: nil, title: nil, kind: nil, warnings: [], error: "cancelled")))
        launcher.launches[0].onExit(1, false, "")
        XCTAssertEqual(notifier.posts.count, 0)
        XCTAssertEqual(s.jobs[0].state, .cancelled)
    }

    func testRemoveDropsAFinishedRowFromTheListAndTheSavedHistory() {
        let s = makeStore()
        send(s, 1)
        s.remove(s.jobs[0])
        XCTAssertEqual(s.jobs.count, 1, "a running row keeps its place")
        launcher.launches[0].onEvent(okResult())
        launcher.launches[0].onExit(0, false, "")
        s.remove(s.jobs[0])
        XCTAssertTrue(s.jobs.isEmpty)
        XCTAssertTrue(history.load().isEmpty, "the removal is saved")
        XCTAssertEqual(opener.opened, [], "removing never opens or touches the note")
    }

    func testOpenKnowledgeBaseOnlyWhenTheFolderExists() {
        let s = makeStore()
        s.applySettings(MagpieSettings(kbDir: "/kb"))
        XCTAssertTrue(s.openKnowledgeBase())
        XCTAssertEqual(opener.opened, ["/kb"])
        s.applySettings(MagpieSettings(kbDir: "/nowhere"))
        XCTAssertFalse(s.openKnowledgeBase())
        XCTAssertEqual(opener.opened, ["/kb"])
    }

    func testPastingTheSameLinkTwiceFlagsTheRunningRow() {
        let s = makeStore()
        send(s, 1)
        send(s, 1)
        XCTAssertEqual(s.jobs.count, 1)
        XCTAssertEqual(s.highlightedJobID, s.jobs[0].id)
        XCTAssertEqual(launcher.launches.count, 1)
    }

    func testShutdownStopsEveryRunningJob() {
        let s = makeStore()
        send(s, 1); send(s, 2)
        s.shutdown()
        XCTAssertEqual(launcher.terminated, 2)
    }
}
