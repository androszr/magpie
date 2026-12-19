import XCTest
@testable import MagpieCore

final class JobQueueTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_700_000_000)

    private func add(_ q: inout JobQueue, _ n: Int) -> (UUID?, [QueueEffect]) {
        let o = q.enqueue(input: "https://example.com/\(n)", kind: .link, now: t0)
        return (o.job?.id, o.effects)
    }

    private func ok(_ path: String = "/kb/n.md") -> PipelineEvent {
        .result(PipelineResult(status: "ok", notePath: path, title: "T", kind: "article", warnings: [], error: nil))
    }

    func testEnqueueStartsOnlyWhileUnderMaxParallel() {
        var q = JobQueue(maxParallel: 2)
        let (a, ea) = add(&q, 1), (b, eb) = add(&q, 2), (c, ec) = add(&q, 3)
        XCTAssertEqual(ea, [.start(a!)])
        XCTAssertEqual(eb, [.start(b!)])
        XCTAssertEqual(ec, [])
        XCTAssertEqual(q.jobs.first { $0.id == c! }?.state, .queued)
        XCTAssertEqual(q.runningCount, 2)
        XCTAssertEqual(q.queuedCount, 1)
    }

    func testFiveLinksAtTwoRunTwoAndTheRestWaitThenStartAsOthersExit() {
        var q = JobQueue(maxParallel: 2)
        let ids = (1...5).map { add(&q, $0).0! }
        XCTAssertEqual(q.runningCount, 2)
        XCTAssertEqual(q.queuedCount, 3)
        let fx = q.processExited(id: ids[0], code: 0, signal: false, now: t0)
        XCTAssertTrue(fx.contains(.start(ids[2])), "the oldest waiting job starts first")
        XCTAssertEqual(q.queuedCount, 2)
    }

    func testFinishingFailingAndCancellingEachStartTheOldestQueued() {
        for how in 0..<3 {
            var q = JobQueue(maxParallel: 1)
            let a = add(&q, 1).0!, b = add(&q, 2).0!, _ = add(&q, 3).0!
            var fx: [QueueEffect]
            switch how {
            case 0: fx = q.processExited(id: a, code: 0, signal: false, now: t0)
            case 1: fx = q.processExited(id: a, code: 1, signal: false, now: t0)
            default: fx = q.cancel(id: a, now: t0)
            }
            XCTAssertTrue(fx.contains(.start(b)), "case \(how)")
        }
    }

    func testCancellingAQueuedJobRemovesItWithoutTerminate() {
        var q = JobQueue(maxParallel: 1)
        _ = add(&q, 1)
        let b = add(&q, 2).0!
        let fx = q.cancel(id: b, now: t0)
        XCTAssertEqual(fx, [])
        XCTAssertNil(q.jobs.first { $0.id == b })
    }

    func testCancellingARunningJobTerminatesAndIgnoresLateOutput() {
        var q = JobQueue(maxParallel: 1)
        let a = add(&q, 1).0!
        let fx = q.cancel(id: a, now: t0)
        XCTAssertEqual(fx, [.terminate(a)])
        XCTAssertEqual(q.jobs.first?.state, .cancelled)
        let late = q.apply(event: .result(PipelineResult(status: "failed", notePath: nil, title: nil, kind: nil, warnings: [], error: "cancelled")), to: a, now: t0)
        XCTAssertEqual(late, [], "no notification for a cancel")
        XCTAssertEqual(q.processExited(id: a, code: 1, signal: false, now: t0), [])
        XCTAssertEqual(q.jobs.first?.state, .cancelled)
    }

    func testRemoveTakesOnlyAFinishedJobOffTheList() {
        var q = JobQueue(maxParallel: 1)
        let a = add(&q, 1).0!, b = add(&q, 2).0!
        XCTAssertFalse(q.remove(id: a), "a running job is cancelled, not removed")
        XCTAssertFalse(q.remove(id: b), "a waiting job is cancelled, not removed")
        _ = q.processExited(id: a, code: 1, signal: false, now: t0)
        XCTAssertTrue(q.remove(id: a))
        XCTAssertNil(q.jobs.first { $0.id == a })
        XCTAssertEqual(q.jobs.map(\.id), [b])
    }

    func testDuplicateInputIsNotAddedAgain() {
        var q = JobQueue(maxParallel: 2)
        let first = q.enqueue(input: "https://example.com/1", kind: .link, now: t0)
        let again = q.enqueue(input: "https://example.com/1", kind: .link, now: t0)
        XCTAssertTrue(again.duplicate)
        XCTAssertEqual(again.duplicateOf, first.job?.id)
        XCTAssertEqual(again.effects, [])
        XCTAssertEqual(q.jobs.count, 1)
    }

    func testSameLinkIntoAnotherKnowledgeBaseIsNotADuplicate() {
        var q = JobQueue(maxParallel: 2)
        let first = q.enqueue(input: "https://example.com/1", kind: .link, kbId: "ai-corporate", now: t0)
        let same = q.enqueue(input: "https://example.com/1", kind: .link, kbId: "ai-corporate", now: t0)
        XCTAssertTrue(same.duplicate)
        XCTAssertEqual(same.duplicateOf, first.job?.id)
        let other = q.enqueue(input: "https://example.com/1", kind: .link, kbId: "cooking", now: t0)
        XCTAssertFalse(other.duplicate)
        XCTAssertEqual(other.job?.kbId, "cooking")
        XCTAssertEqual(q.jobs.count, 2)
    }

    func testLoweringMaxParallelNeverTerminatesRaisingStartsQueued() {
        var q = JobQueue(maxParallel: 3)
        let ids = (1...5).map { add(&q, $0).0! }
        XCTAssertEqual(q.setMaxParallel(1, now: t0), [])
        XCTAssertEqual(q.runningCount, 3)
        let fx = q.setMaxParallel(4, now: t0)
        XCTAssertEqual(fx, [.start(ids[3])])
        XCTAssertEqual(q.setMaxParallel(99, now: t0), [], "four are running; one still waits")
        XCTAssertEqual(q.maxParallel, 4)
        XCTAssertEqual(q.queuedCount, 1)
    }

    func testOkResultNotifiesAndOpensOnlyWhenAsked() {
        var q = JobQueue(maxParallel: 1, openWhenDone: false)
        let a = add(&q, 1).0!
        XCTAssertEqual(q.apply(event: ok(), to: a, now: t0), [.notify(a)])
        var r = JobQueue(maxParallel: 1, openWhenDone: true)
        let b = add(&r, 1).0!
        XCTAssertEqual(r.apply(event: ok("/kb/z.md"), to: b, now: t0), [.notify(b), .openNote("/kb/z.md")])
    }

    func testExitWithoutResultIsACrashAndNotifies() {
        var q = JobQueue(maxParallel: 1)
        let a = add(&q, 1).0!
        let fx = q.processExited(id: a, code: 0, signal: true, now: t0)
        XCTAssertEqual(fx, [.notify(a)])
        XCTAssertEqual(q.jobs.first?.state, .failed(reason: .crashed))
    }

    func testMaxParallelIsClampedToOneToFour() {
        XCTAssertEqual(JobQueue(maxParallel: 0).maxParallel, 1)
        XCTAssertEqual(JobQueue(maxParallel: 12).maxParallel, 4)
    }

    func testFinishedJobsBeyondTwentyAreDropped() {
        var q = JobQueue(maxParallel: 1)
        for n in 1...25 {
            let id = add(&q, n).0!
            _ = q.apply(event: ok(), to: id, now: t0)
            _ = q.processExited(id: id, code: 0, signal: false, now: t0)
        }
        XCTAssertEqual(q.jobs.count, 20)
    }

    func testAJobWaitsForItsProcessToExitBeforeTheSlotFrees() {
        var q = JobQueue(maxParallel: 1)
        let a = add(&q, 1).0!
        let b = add(&q, 2).0!
        XCTAssertEqual(q.apply(event: ok(), to: a, now: t0), [.notify(a)])
        XCTAssertEqual(q.queuedCount, 1)
        XCTAssertEqual(q.processExited(id: a, code: 0, signal: false, now: t0), [.start(b)])
    }

    func testLaunchFailureFailsTheJobAndStartsTheNext() {
        var q = JobQueue(maxParallel: 1)
        let a = add(&q, 1).0!
        let b = add(&q, 2).0!
        let fx = q.launchFailed(id: a, reason: .pipelineMissing, now: t0)
        XCTAssertEqual(fx, [.notify(a), .start(b)])
    }
}
