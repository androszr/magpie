import XCTest
@testable import MagpieCore

final class FakeLauncher: PipelineLaunching {
    struct Launch {
        let input: String
        var base: String? = nil
        let onEvent: (PipelineEvent) -> Void
        let onExit: (Int32, Bool, String) -> Void
    }
    var launches: [Launch] = []
    var terminated = 0
    var failure: Error?

    func launch(input: String, base: String?, onEvent: @escaping (PipelineEvent) -> Void, onExit: @escaping (Int32, Bool, String) -> Void) throws -> PipelineHandle {
        if let failure = failure { throw failure }
        launches.append(Launch(input: input, base: base, onEvent: onEvent, onExit: onExit))
        return PipelineHandle { [unowned self] in self.terminated += 1 }
    }
}

final class FakeOpener: NoteOpening {
    var opened: [String] = []
    func open(path: String) { opened.append(path) }
}

/// An opener whose app is slow to come up: the open finishes only when the test says so.
final class SlowOpener: NoteOpening {
    var opened: [String] = []
    var pending: [() -> Void] = []
    func open(path: String) { opened.append(path) }
    func open(path: String, done: @escaping () -> Void) {
        opened.append(path)
        pending.append(done)
    }
}

@MainActor
final class JobsStoreTests: XCTestCase {
    private var launcher = FakeLauncher()
    private var opener = FakeOpener()
    private var history = JobHistory(url: tempDir().appendingPathComponent("h.json"))
    private var existing: Set<String> = []

    private func makeStore() -> JobsStore {
        JobsStore(launcher: launcher, history: history, opener: opener, fileExists: { [existing] in existing.contains($0) })
    }

    private func okResult(_ note: String) -> PipelineEvent {
        .result(PipelineResult(status: "ok", notePath: note, title: "T", kind: "article", warnings: [], error: nil))
    }

    func testPrefillFillsEmptyDraftFromLink() {
        let s = makeStore()
        XCTAssertTrue(s.prefill(from: " https://example.com/a "))
        XCTAssertEqual(s.draft, "https://example.com/a")
        XCTAssertTrue(s.canIngest)
    }

    func testPrefillIgnoresPlainTextAndKeepsTypedDraft() {
        let s = makeStore()
        XCTAssertFalse(s.prefill(from: "just some words"))
        XCTAssertEqual(s.draft, "")
        XCTAssertFalse(s.canIngest)
        s.draft = "https://typed.example"
        XCTAssertFalse(s.prefill(from: "https://other.example"))
        XCTAssertEqual(s.draft, "https://typed.example")
    }

    func testPanelShownPrefillsEveryOpenButFiresOncePerShow() {
        let s = makeStore()
        var reads = 0
        s.panelShown(clipboard: { reads += 1; return "https://example.com/1" })
        XCTAssertEqual(s.draft, "https://example.com/1")
        XCTAssertEqual(reads, 1)
        s.panelShown(clipboard: { reads += 1; return "https://example.com/2" })
        XCTAssertEqual(reads, 1, "the clipboard is not read again within one show")
        XCTAssertEqual(s.draft, "https://example.com/1", "a second signal in the same show does nothing")
        s.panelHidden()
        s.draft = ""
        s.panelShown(clipboard: { "https://example.com/3" })
        XCTAssertEqual(s.draft, "https://example.com/3", "a later open prefills again")
        s.panelHidden()
        s.draft = "https://typed.example"
        s.panelShown(clipboard: { "https://example.com/4" })
        XCTAssertEqual(s.draft, "https://typed.example")
    }

    func testPrefillSkipsALinkAlreadySentButOffersAFailedOneAgain() {
        let s = makeStore()
        XCTAssertTrue(s.prefill(from: "https://example.com/a"))
        s.ingest()
        XCTAssertEqual(s.draft, "")
        XCTAssertFalse(s.prefill(from: "https://example.com/a"), "a running job's link is not offered again")
        launcher.launches[0].onEvent(okResult("/kb/a.md"))
        launcher.launches[0].onExit(0, false, "")
        XCTAssertFalse(s.prefill(from: " https://example.com/a "), "nor a finished one's")
        XCTAssertEqual(s.draft, "")

        XCTAssertTrue(s.prefill(from: "https://example.com/b"))
        s.ingest()
        launcher.launches[1].onExit(1, false, "")
        XCTAssertTrue(s.prefill(from: "https://example.com/b"), "a failed job's link is offered for a retry")
    }

    func testCopiedVideoFileFillsBox() {
        existing = ["/Users/me/clip.mp4"]
        let s = makeStore()
        XCTAssertTrue(s.prefill(from: "/Users/me/clip.mp4"))
        XCTAssertEqual(s.draft, "/Users/me/clip.mp4")
    }

    func testIngestRunsJobFromWaitingToWorkingToDone() {
        let s = makeStore()
        s.draft = "https://example.com/a"
        s.ingest()
        XCTAssertEqual(s.draft, "")
        XCTAssertEqual(launcher.launches.map { $0.input }, ["https://example.com/a"])
        XCTAssertEqual(s.jobs[0].state, .running)
        launcher.launches[0].onEvent(.progress(stage: "fetching", message: "x"))
        XCTAssertEqual(s.jobs[0].latestStage, "fetching")
        launcher.launches[0].onEvent(okResult("/kb/n.md"))
        launcher.launches[0].onExit(0, false, "")
        XCTAssertEqual(s.jobs[0].state, .succeeded(notePath: "/kb/n.md", kind: "article", warnings: []))
    }

    func testFailureShowsReason() {
        let s = makeStore()
        s.draft = "https://example.com/a"
        s.ingest()
        launcher.launches[0].onEvent(.result(PipelineResult(status: "failed", notePath: nil, title: nil, kind: nil, warnings: [], error: "fetch_failed")))
        launcher.launches[0].onExit(1, false, "")
        XCTAssertEqual(s.jobs[0].state, .failed(reason: .pipeline("fetch_failed")))
    }

    func testSecondJobWaitsForFirstToExit() {
        let s = makeStore()
        s.draft = "https://example.com/1"; s.ingest()
        s.draft = "https://example.com/2"; s.ingest()
        XCTAssertEqual(launcher.launches.count, 1)
        XCTAssertEqual(s.jobs[0].state, .queued)
        XCTAssertEqual(s.jobs[1].state, .running)
        launcher.launches[0].onEvent(okResult("/kb/1.md"))
        XCTAssertEqual(launcher.launches.count, 1, "the process has not exited yet")
        launcher.launches[0].onExit(0, false, "")
        XCTAssertEqual(launcher.launches.map { $0.input }, ["https://example.com/1", "https://example.com/2"])
        XCTAssertEqual(s.jobs[0].state, .running)
    }

    func testOpenNoteOnlyWhenFileExists() {
        existing = ["/kb/n.md"]
        let s = makeStore()
        s.draft = "https://example.com/a"; s.ingest()
        launcher.launches[0].onEvent(okResult("/kb/n.md"))
        launcher.launches[0].onExit(0, false, "")
        XCTAssertTrue(s.canOpenNote(s.jobs[0]))
        s.openNote(s.jobs[0])
        XCTAssertEqual(opener.opened, ["/kb/n.md"])

        existing = []
        let s2 = makeStore()
        let missing = Job(input: "https://x.y", inputKind: .link, state: .succeeded(notePath: "/gone.md", kind: "article", warnings: []))
        s2.jobs = [missing]
        XCTAssertFalse(s2.canOpenNote(missing))
        s2.openNote(missing)
        XCTAssertEqual(opener.opened, ["/kb/n.md"])
    }

    func testOpenNoteIgnoresRepeatClicksWhileOpening() {
        existing = ["/kb/n.md"]
        let slow = SlowOpener()
        let s = JobsStore(launcher: launcher, history: history, opener: slow, fileExists: { [existing] in existing.contains($0) })
        s.draft = "https://example.com/a"; s.ingest()
        launcher.launches[0].onEvent(okResult("/kb/n.md"))
        launcher.launches[0].onExit(0, false, "")
        let job = s.jobs[0]

        s.openNote(job)
        XCTAssertTrue(s.isOpeningNote(job))
        s.openNote(job)
        XCTAssertEqual(slow.opened, ["/kb/n.md"], "a second click while the note is opening does nothing")

        slow.pending.removeFirst()()
        XCTAssertFalse(s.isOpeningNote(job))
        s.openNote(job)
        XCTAssertEqual(slow.opened, ["/kb/n.md", "/kb/n.md"], "once opened, Open works again")
    }

    func testTerminalTransitionSavesHistory() {
        let s = makeStore()
        s.draft = "https://example.com/a"; s.ingest()
        launcher.launches[0].onEvent(okResult("/kb/n.md"))
        let saved = history.load()
        XCTAssertEqual(saved.count, 1)
        XCTAssertEqual(saved[0].state, .succeeded(notePath: "/kb/n.md", kind: "article", warnings: []))
    }

    func testLaunchFailureMarksJobFailed() {
        launcher.failure = PipelineError.pipelineMissing
        let s = makeStore()
        s.draft = "https://example.com/a"; s.ingest()
        XCTAssertEqual(s.jobs[0].state, .failed(reason: .pipelineMissing))
    }

    func testShutdownTerminatesRunningJob() {
        let s = makeStore()
        s.draft = "https://example.com/a"; s.ingest()
        s.shutdown()
        XCTAssertEqual(launcher.terminated, 1)
    }

    func testIngestStampsTheCurrentKnowledgeBaseOnTheJob() {
        let s = makeStore()
        s.applyBases(KnowledgeBaseList.decode(Fixture.data("kb-list.json")))
        s.draft = "https://example.com/a"; s.ingest()
        XCTAssertEqual(s.jobs[0].kbId, "cooking")
        XCTAssertEqual(launcher.launches[0].base, "cooking")
        XCTAssertEqual(s.baseCaption(for: s.jobs[0]), "Cooking")
        // switching later does not move the job that is already queued
        var list = s.bases
        list.current = "ai-corporate"
        s.applyBases(list)
        XCTAssertEqual(s.jobs[0].kbId, "cooking")
        s.draft = "https://example.com/a"; s.ingest()
        XCTAssertEqual(s.jobs.count, 2, "the same link into another knowledge base is its own job")
        XCTAssertEqual(launcher.launches.count, 1, "the second waits for the one slot")
    }

    func testBeforeTheListIsLoadedAJobNamesNoBase() {
        let s = makeStore()
        XCTAssertFalse(s.bases.loaded)
        s.draft = "https://example.com/a"; s.ingest()
        XCTAssertNil(s.jobs[0].kbId)
        XCTAssertNil(launcher.launches[0].base)
        XCTAssertNil(s.baseCaption(for: s.jobs[0]), "one knowledge base: no caption")
    }

    func testAJobFromBeforeKnowledgeBasesIsCaptionedAICorporate() {
        let s = makeStore()
        s.applyBases(KnowledgeBaseList.decode(Fixture.data("kb-list.json")))
        XCTAssertEqual(s.bases.current, "cooking")
        XCTAssertEqual(s.baseCaption(for: Job(input: "x", inputKind: .link)), "AI Corporate")
    }

    func testFileURLDraftIsPassedAsPath() {
        existing = ["/Users/me/a clip.mov"]
        let s = makeStore()
        s.draft = "file:///Users/me/a%20clip.mov"
        XCTAssertTrue(s.canIngest)
        s.ingest()
        XCTAssertEqual(launcher.launches[0].input, "/Users/me/a clip.mov")
    }
}
