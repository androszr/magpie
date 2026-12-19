import XCTest
@testable import MagpieCore

private final class LibraryFakeRunner: LibraryCommandRunning, @unchecked Sendable {
    private let lock = NSLock()
    private var _calls: [[String]] = []
    var handler: ([String]) async throws -> LibraryOutput = { _ in LibraryOutput(stdout: Data("{}".utf8), exitCode: 0) }
    var quitCalls = 0
    func terminateAllForQuit() { lock.withLock { quitCalls += 1 } }
    var calls: [[String]] { lock.withLock { _calls } }
    func run(_ arguments: [String]) async throws -> LibraryOutput {
        lock.withLock { _calls.append(arguments) }
        return try await handler(arguments)
    }
    func calls(starting word: String) -> [[String]] { calls.filter { $0.first == word } }
}

private final class LibraryFakeOpener: NoteOpening {
    var opened: [String] = []
    func open(path: String) { opened.append(path) }
}

private final class LibraryEvents: @unchecked Sendable {
    private let lock = NSLock()
    var all: [(String, [String: AnalyticsValue])] = []
    func add(_ e: String, _ p: [String: AnalyticsValue]) { lock.withLock { all.append((e, p)) } }
}

private final class RelatedGate: @unchecked Sendable {
    private let lock = NSLock()
    private var used = false
    func takeFirst() -> Bool { lock.withLock { defer { used = true }; return !used } }
}

private func fixtureOutput(_ name: String, exit: Int32 = 0) -> LibraryOutput { LibraryOutput(stdout: Fixture.data(name), exitCode: exit) }

@MainActor
final class LibraryStoreTests: XCTestCase {
    private var runner = LibraryFakeRunner()
    private var opener = LibraryFakeOpener()
    private var events = LibraryEvents()
    private var web: [URL] = []
    private var files: [String: String] = [
        "/kb/notes/agents.md": String(decoding: Fixture.data("note-article.md"), as: UTF8.self),
        "/kb/notes/second.md": String(decoding: Fixture.data("note-video.md"), as: UTF8.self),
        "/kb/baseline.md": "# Where we are today\n\nText.",
    ]

    override func setUp() {
        runner = LibraryFakeRunner(); opener = LibraryFakeOpener(); events = LibraryEvents(); web = []
    }

    private func makeStore(kbExists: Bool = true, askHistory: AskHistory? = nil) -> LibraryStore {
        let events = self.events
        return LibraryStore(
            runner: runner, opener: opener, kbDir: "/kb",
            readFile: { [files] in files[$0] },
            directoryExists: { _ in kbExists },
            sleeper: { _ in }, debounceNanos: 0,
            openWeb: { [unowned self] in self.web.append($0) },
            track: { events.add($0, $1) },
            now: { Date(timeIntervalSince1970: 1_800_000_000) },
            askHistory: askHistory
        )
    }

    private func routeDefault() {
        runner.handler = { args in
            switch args.first {
            case "list": return fixtureOutput("library-list.json")
            case "search": return fixtureOutput("library-search.json")
            case "facets": return fixtureOutput("library-facets.json")
            case "related": return fixtureOutput("library-related.json")
            case "ask", "digest": return fixtureOutput("library-answer-ok.json")
            default: return LibraryOutput(stdout: Data(), exitCode: 2)
            }
        }
    }

    // MARK: listing

    func testAListLongerThanOnePageOffersTheRestAndAppendsIt() async {
        func page(_ paths: [String], total: Int) -> LibraryOutput {
            let rows = paths.map { "{\"title\": \"t\", \"path\": \"\($0)\", \"kind\": \"article\"}" }.joined(separator: ",")
            return LibraryOutput(stdout: Data("{\"backend\": \"fts\", \"total\": \(total), \"results\": [\(rows)]}".utf8), exitCode: 0)
        }
        let first = (0..<200).map { "/kb/notes/n\($0).md" }
        runner.handler = { args in
            switch args.first {
            case "list": return args.contains("--offset") ? page(["/kb/notes/n199.md", "/kb/notes/old.md"], total: 201) : page(first, total: 201)
            case "facets": return fixtureOutput("library-facets.json")
            default: return LibraryOutput(stdout: Data(), exitCode: 2)
            }
        }
        let store = makeStore()
        store.windowOpened()
        await store.waitForListing()
        XCTAssertEqual(store.rows.count, 200)
        XCTAssertTrue(store.canLoadMore)
        store.loadMore()
        XCTAssertTrue(store.loadingMore)
        await store.waitForListing()
        XCTAssertEqual(runner.calls(starting: "list").last, ["list", "--limit", "200", "--offset", "200", "--json"])
        XCTAssertEqual(store.rows.count, 201)
        XCTAssertEqual(store.rows.last?.path, "/kb/notes/old.md")
        XCTAssertFalse(store.loadingMore)
        XCTAssertFalse(store.canLoadMore)
    }

    func testNothingMoreOfferedWhenTheWholeListIsShown() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened()
        await store.waitForListing()
        XCTAssertFalse(store.canLoadMore)   // two notes, total two: nothing more to show
        store.loadMore()
        XCTAssertFalse(store.loadingMore)
    }

    func testEmptyQueryListsNewestFirstFromTheList() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened()
        await store.waitForListing()
        XCTAssertEqual(runner.calls(starting: "list").first, ["list", "--limit", "200", "--json"])
        XCTAssertEqual(store.rows.map(\.path), ["/kb/notes/agents.md", "/kb/notes/second.md"])
        XCTAssertEqual(store.listState, .loaded)
        XCTAssertEqual(store.total, 2)
    }

    func testAQueryListsMatchingRowsWithSplitArguments() async {
        routeDefault()
        let store = makeStore()
        store.query = "  agent   plan "
        await store.waitForListing()
        XCTAssertEqual(runner.calls(starting: "search").last, ["search", "--limit", "50", "--json", "--", "agent", "plan"])
        XCTAssertEqual(store.rows.map(\.title), ["Agents at work", "Loose match"])
        XCTAssertEqual(store.rows.first?.summary, "Agents plan and act.")
    }

    func testFilterChangeRequeriesWithItsFlag() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened(); await store.waitForListing()
        store.setFilter("vendor", "Anthropic")
        await store.waitForListing()
        XCTAssertEqual(runner.calls(starting: "list").last, ["list", "--vendor", "Anthropic", "--limit", "200", "--json"])
        XCTAssertTrue(events.all.contains { $0.0 == "library_filter_used" && $0.1["facet"] == "vendor" })
        store.setFilter("vendor", nil)
        await store.waitForListing()
        XCTAssertEqual(runner.calls(starting: "list").last, ["list", "--limit", "200", "--json"])
    }

    func testOutOfOrderRepliesLeaveTheLatestQuerysRows() async throws {
        let slowRows = LibraryOutput(stdout: Data(#"{"backend":"fts","results":[{"title":"STALE","path":"/kb/notes/stale.md"}]}"#.utf8), exitCode: 0)
        let freshRows = LibraryOutput(stdout: Data(#"{"backend":"fts","results":[{"title":"FRESH","path":"/kb/notes/fresh.md"}]}"#.utf8), exitCode: 0)
        runner.handler = { args in
            if args.contains("ab") {
                _ = try? await Task.sleep(nanoseconds: 300_000_000)   // ignores cancellation, as a slow child might
                return slowRows
            }
            return freshRows
        }
        let store = makeStore()
        store.query = "ab"
        while runner.calls(starting: "search").isEmpty { await Task.yield() }
        store.query = "abc"
        await store.waitForListing()
        try await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertEqual(store.rows.map(\.title), ["FRESH"])
    }

    func testASupersededTaskIsCancelled() async throws {
        final class Flag: @unchecked Sendable { var cancelled = false }
        let flag = Flag()
        runner.handler = { args in
            if args.contains("one") {
                do { try await Task.sleep(nanoseconds: 5_000_000_000) } catch { flag.cancelled = true; throw error }
            }
            return fixtureOutput("library-search.json")
        }
        let store = makeStore()
        store.query = "one"
        while runner.calls(starting: "search").isEmpty { await Task.yield() }
        store.query = "two"
        await store.waitForListing()
        try await Task.sleep(nanoseconds: 100_000_000)
        XCTAssertTrue(flag.cancelled)
        XCTAssertEqual(store.listState, .loaded)
    }

    func testExitOneIsTheEmptyState() async {
        runner.handler = { _ in LibraryOutput(stdout: Data(#"{"terms":["x"],"backend":"fts","results":[]}"#.utf8), exitCode: 1) }
        let store = makeStore()
        store.query = "zzz"
        await store.waitForListing()
        XCTAssertEqual(store.listState, .empty)
        XCTAssertTrue(store.rows.isEmpty)
    }

    func testUnparseableOutputIsAFailedState() async {
        runner.handler = { _ in LibraryOutput(stdout: Data("oops".utf8), exitCode: 0) }
        let store = makeStore()
        store.windowOpened()
        await store.waitForListing()
        XCTAssertEqual(store.listState, .failed(LibraryText.listFailed))
    }

    func testScanBackendSetsTheSimpleSearchNote() async {
        runner.handler = { _ in LibraryOutput(stdout: Data(#"{"backend":"scan","results":[{"title":"A","path":"/kb/notes/a.md"}]}"#.utf8), exitCode: 0) }
        let store = makeStore()
        store.query = "a"
        await store.waitForListing()
        XCTAssertEqual(store.simpleSearchNote, LibraryText.simpleSearch)
    }

    func testMissingKnowledgeBaseAndMissingCommandStates() async {
        routeDefault()
        let none = makeStore(kbExists: false)
        none.windowOpened(); await none.waitForListing()
        XCTAssertEqual(none.listState, .noKnowledgeBase)
        XCTAssertTrue(runner.calls(starting: "list").isEmpty)

        runner.handler = { _ in throw LibraryError.pipelineMissing }
        let missing = makeStore()
        missing.windowOpened(); await missing.waitForListing()
        XCTAssertEqual(missing.listState, .failed(LibraryText.pipelineMissing))
    }

    // MARK: reading

    func testSelectingARowLoadsTheNoteAndItsRelatedNotes() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened(); await store.waitForListing()
        store.select(store.rows[0])
        await store.waitForSelection()
        XCTAssertEqual(store.selectedPath, "/kb/notes/agents.md")
        XCTAssertEqual(store.documentTitle, "Agents at work")
        XCTAssertFalse(store.documentBlocks.isEmpty)
        XCTAssertEqual(store.sourceLink, URL(string: "https://example.com/agents"))
        XCTAssertEqual(store.related.map(\.path), ["/kb/notes/second.md", "/kb/notes/again.md"])
        XCTAssertTrue(store.related[1].duplicate)
        XCTAssertEqual(runner.calls(starting: "related").last, ["related", "/kb/notes/agents.md", "--json"])
    }

    func testRelatedExitOneShowsThePlainMessage() async {
        routeDefault()
        let base = runner.handler
        runner.handler = { args in
            if args.first == "related" { return LibraryOutput(stdout: Data(#"{"error":"index_unavailable"}"#.utf8), exitCode: 1) }
            return try await base(args)
        }
        let store = makeStore()
        store.windowOpened(); await store.waitForListing()
        store.select(store.rows[0]); await store.waitForSelection()
        XCTAssertEqual(store.relatedMessage, LibraryText.noRelated)
        XCTAssertTrue(store.related.isEmpty)
    }

    func testUnreadableNoteShowsAMessage() async {
        routeDefault()
        let store = makeStore()
        store.select(NoteRow(title: "Gone", path: "/kb/notes/gone.md"))
        await store.waitForSelection()
        XCTAssertNotNil(store.documentMessage)
    }

    func testRelatedNoteOpensAndBackReturns() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened(); await store.waitForListing()
        store.select(store.rows[0]); await store.waitForSelection()
        store.openRelated(store.related[0]); await store.waitForSelection()
        XCTAssertEqual(store.selectedPath, "/kb/notes/second.md")
        XCTAssertTrue(store.canGoBack)
        store.goBack(); await store.waitForSelection()
        XCTAssertEqual(store.selectedPath, "/kb/notes/agents.md")
        XCTAssertFalse(store.canGoBack)
        let vias = events.all.filter { $0.0 == "library_note_opened" }.compactMap { $0.1["via"] }
        XCTAssertEqual(vias, [.string("browse"), .string("related"), .string("back")])
    }

    func testLinkActionsAreApplied() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened(); await store.waitForListing(); await store.waitForFacets()
        store.select(store.rows[0]); await store.waitForSelection()
        store.handleLink("second.md"); await store.waitForSelection()
        XCTAssertEqual(store.selectedPath, "/kb/notes/second.md")
        store.handleLink("../topics/agents.md"); await store.waitForListing()
        XCTAssertEqual(store.filters.topic, "agents")
        XCTAssertEqual(store.tab, .browse)
        store.handleLink("../entities/vendor-anthropic.md"); await store.waitForListing()
        XCTAssertEqual(store.filters.vendor, "Anthropic")
        store.handleLink("../baseline.md"); await store.waitForSelection()
        XCTAssertEqual(store.selectedPath, "/kb/baseline.md")
        store.handleLink("https://example.com/p")
        XCTAssertEqual(web, [URL(string: "https://example.com/p")!])
        store.handleLink("file:///etc/passwd")
        XCTAssertEqual(web.count, 1)
        XCTAssertEqual(store.selectedPath, "/kb/baseline.md")
    }

    // MARK: asking

    func testAskHappyPath() async {
        routeDefault()
        let store = makeStore()
        store.question = "  What do agents do?  "
        store.ask()
        XCTAssertTrue(store.isAsking)
        await store.waitForAsk()
        guard case .answered(let a) = store.askState else { return XCTFail("\(store.askState)") }
        XCTAssertEqual(a.paragraphs.count, 2)
        XCTAssertEqual(runner.calls(starting: "ask").last, ["ask", "--json", "--", "What do agents do?"])
    }

    func testSaveFlagOnlyWhenTicked() async {
        routeDefault()
        let store = makeStore()
        store.question = "q"; store.saveAnswer = true
        store.ask(); await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "ask").last, ["ask", "--save", "--json", "--", "q"])
        store.saveAnswer = false
        store.ask(); await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "ask").last, ["ask", "--json", "--", "q"])
    }

    func testFailureReasonsMapToTheirSentences() async {
        for (reason, expected) in [
            ("nothing_retrieved", "Nothing in the knowledge base matches this question."),
            ("nothing_cited", "The notes do not answer this.\nPricing"),
            ("claude_failed", "The Mac's Claude program could not be reached. Open Doctor."),
            ("invalid_output", "Something went wrong. Try again."),
            ("surprise", "Something went wrong. Try again."),
        ] {
            runner.handler = { _ in
                LibraryOutput(stdout: Data(#"{"event":"answer","status":"failed","not_covered":["Pricing"],"error":"\#(reason)"}"#.utf8), exitCode: 1)
            }
            let store = makeStore()
            store.question = "q"; store.ask(); await store.waitForAsk()
            XCTAssertEqual(store.askState, .failed(expected), reason)
        }
    }

    func testStopCancelsTheQuestion() async throws {
        final class Flag: @unchecked Sendable { var cancelled = false }
        let flag = Flag()
        runner.handler = { _ in
            do { try await Task.sleep(nanoseconds: 5_000_000_000) } catch { flag.cancelled = true; throw error }
            return fixtureOutput("library-answer-ok.json")
        }
        let store = makeStore()
        store.question = "q"; store.ask()
        while runner.calls(starting: "ask").isEmpty { await Task.yield() }
        store.stopAsking()
        await store.waitForAsk()
        XCTAssertEqual(store.askState, .idle)
        XCTAssertTrue(flag.cancelled)
        XCTAssertTrue(events.all.contains { $0.0 == "library_asked" && $0.1["status"] == "cancelled" })
    }

    func testASecondReturnWhileAskingIsIgnored() async {
        routeDefault()
        let store = makeStore()
        store.question = "one"; store.ask()
        store.question = "two"; store.ask()
        await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "ask").count, 1)
    }

    func testEmptyAndOverlongQuestionsDoNotRun() async {
        routeDefault()
        let store = makeStore()
        store.question = "   "; store.ask()
        XCTAssertEqual(store.askState, .idle)
        store.question = String(repeating: "x", count: 2001); store.ask()
        XCTAssertEqual(store.askState, .failed(LibraryText.tooLong))
        XCTAssertTrue(runner.calls(starting: "ask").isEmpty)
    }

    func testACitationButtonOpensTheSourceNote() async {
        routeDefault()
        let store = makeStore()
        store.question = "q"; store.ask(); await store.waitForAsk()
        guard case .answered(let a) = store.askState else { return XCTFail() }
        store.tab = .ask
        store.openCitation(a.source(2)!)
        await store.waitForSelection()
        XCTAssertEqual(store.tab, .browse)
        XCTAssertEqual(store.selectedPath, "/kb/notes/second.md")
        XCTAssertTrue(events.all.contains { $0.0 == "library_note_opened" && $0.1["via"] == "citation" })
    }

    func testDigestRunsThroughTheSameMachine() async {
        routeDefault()
        let store = makeStore()
        store.digest(.topic("agents")); await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "digest").last, ["digest", "--topic", "agents", "--json"])
        store.digest(.thisMonth); await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "digest").last?.prefix(3).map { $0 }, ["digest", "--since", "2027-01-01"])
        store.digest(.baseline); await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "digest").last, ["digest", "--baseline", "--json"])
        store.digest(.disagreements); await store.waitForAsk()
        XCTAssertEqual(runner.calls(starting: "digest").last, ["digest", "--disagreements", "--json"])
    }

    // MARK: window life

    func testClosingTheWindowStopsAQuestionAndALatchResetsPerAppearance() async throws {
        runner.handler = { args in
            if args.first == "ask" { try await Task.sleep(nanoseconds: 5_000_000_000) }
            return fixtureOutput(args.first == "facets" ? "library-facets.json" : "library-list.json")
        }
        let store = makeStore()
        store.windowOpened()
        store.windowOpened()   // a second appear without a close is not a second open
        await store.waitForFacets()
        XCTAssertEqual(events.all.filter { $0.0 == "library_opened" }.count, 1)
        store.question = "q"; store.ask()
        while runner.calls(starting: "ask").isEmpty { await Task.yield() }
        store.windowClosed()
        await store.waitForAsk()
        XCTAssertEqual(store.askState, .idle)
        store.windowOpened()
        await store.waitForFacets()
        XCTAssertEqual(events.all.filter { $0.0 == "library_opened" }.count, 2)
    }

    func testLibraryOpenedCarriesTheBucketAfterTheFacetsLand() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened()
        await store.waitForFacets()
        let opened = events.all.filter { $0.0 == "library_opened" }
        XCTAssertEqual(opened.count, 1)
        XCTAssertEqual(opened.first?.1["notes_bucket"], "10-49")   // the facets fixture says 12 notes
    }

    func testASupersededFacetsReloadStillReportsTheOpenOnce() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened()
        store.reload()   // supersedes the first facets task
        await store.waitForFacets()
        XCTAssertEqual(events.all.filter { $0.0 == "library_opened" }.count, 1)
        XCTAssertEqual(events.all.first { $0.0 == "library_opened" }?.1["notes_bucket"], "10-49")
    }

    func testClosingDuringTheRelatedLookupThenReopeningDeliversRelatedNotes() async throws {
        routeDefault()
        let base = runner.handler
        let first = RelatedGate()
        runner.handler = { args in
            if args.first == "related", first.takeFirst() { try await Task.sleep(nanoseconds: 5_000_000_000) }
            return try await base(args)
        }
        let store = makeStore()
        store.windowOpened(); await store.waitForListing()
        store.select(store.rows[0])
        while runner.calls(starting: "related").isEmpty { await Task.yield() }
        store.windowClosed()
        await store.waitForSelection()
        XCTAssertTrue(store.related.isEmpty)
        XCTAssertNil(store.relatedMessage)
        store.windowOpened()
        await store.waitForSelection()
        XCTAssertEqual(store.related.count, 2)
    }

    func testQuitAsksTheRunnerToTerminateEverything() {
        let store = makeStore()
        store.shutdown()
        XCTAssertEqual(runner.quitCalls, 1)
    }

    func testEditorOnlyOpensMarkdownFiles() async {
        routeDefault()
        files["/kb/notes/evil.sh"] = "# x"
        let store = makeStore()
        store.select(NoteRow(title: "ok", path: "/kb/notes/agents.md")); await store.waitForSelection()
        store.openSelectedInEditor()
        store.select(NoteRow(title: "evil", path: "/kb/notes/evil.sh")); await store.waitForSelection()
        store.openSelectedInEditor()
        XCTAssertEqual(opener.opened, ["/kb/notes/agents.md"])
    }

    // MARK: analytics

    func testNoAnalyticsPropertyContainsTheQueryOrQuestion() async {
        routeDefault()
        let store = makeStore()
        store.windowOpened(); await store.waitForListing(); await store.waitForFacets()
        store.query = "secretquery"; await store.waitForListing()
        store.select(store.rows[0]); await store.waitForSelection()
        store.question = "secretquestion"; store.ask(); await store.waitForAsk()
        XCTAssertTrue(events.all.contains { $0.0 == "library_opened" })
        XCTAssertTrue(events.all.contains { $0.0 == "library_asked" && $0.1["status"] == "ok" && $0.1["sources_cited"] == 2 && $0.1["saved"] == true })
        for (_, props) in events.all {
            for value in props.values {
                if case .string(let s) = value {
                    XCTAssertFalse(s.contains("secret"))
                    XCTAssertFalse(s.contains("/kb"))
                    XCTAssertFalse(s.contains("Agents"))
                }
            }
        }
    }

    // MARK: clear and history

    private func historyFile() -> AskHistory { AskHistory(url: tempDir().appendingPathComponent("ask-history.json")) }

    func testClearEmptiesTheQuestionAndTheAnswer() async {
        routeDefault()
        let store = makeStore()
        store.question = "What is new?"
        store.ask(); await store.waitForAsk()
        XCTAssertTrue(store.canClear)
        store.clearQuestion()
        XCTAssertEqual(store.question, "")
        XCTAssertEqual(store.askState, .idle)
        XCTAssertFalse(store.canClear)
        let e = events.all.filter { $0.0 == "library_ask_cleared" }
        XCTAssertEqual(e.count, 1)
        XCTAssertEqual(e.first?.1["had_answer"], .bool(true))
    }

    func testClearIsRefusedWhileAsking() async {
        runner.handler = { _ in try await Task.sleep(nanoseconds: 5_000_000_000); return fixtureOutput("library-answer-ok.json") }
        let store = makeStore()
        store.question = "Slow one"
        store.ask()
        XCTAssertTrue(store.isAsking)
        store.clearQuestion()
        XCTAssertEqual(store.question, "Slow one")
        XCTAssertTrue(store.isAsking)
        XCTAssertTrue(events.all.filter { $0.0 == "library_ask_cleared" }.isEmpty)
        store.stopAsking()
    }

    func testAnAnswerIsRecordedNewestFirst() async {
        routeDefault()
        let store = makeStore()
        store.question = "First"; store.ask(); await store.waitForAsk()
        store.question = "Second"; store.ask(); await store.waitForAsk()
        XCTAssertEqual(store.pastAsks.map(\.question), ["Second", "First"])
        XCTAssertEqual(store.shownPastAskID, store.pastAsks.first?.id)
        XCTAssertFalse(store.showingSavedAnswer)
    }

    func testAFailedOrStoppedQuestionIsNotRecorded() async throws {
        runner.handler = { _ in fixtureOutput("library-answer-failed.json", exit: 1) }
        let store = makeStore()
        store.question = "Nope"; store.ask(); await store.waitForAsk()
        XCTAssertTrue(store.pastAsks.isEmpty)
        runner.handler = { _ in try await Task.sleep(nanoseconds: 5_000_000_000); return fixtureOutput("library-answer-ok.json") }
        store.ask()
        store.stopAsking()
        await store.waitForAsk()
        XCTAssertTrue(store.pastAsks.isEmpty)
    }

    func testEachDigestIsRecordedWithItsKind() async {
        routeDefault()
        let store = makeStore()
        store.digest(.topic("agents")); await store.waitForAsk()
        store.digest(.thisMonth); await store.waitForAsk()
        store.digest(.baseline); await store.waitForAsk()
        store.digest(.disagreements); await store.waitForAsk()
        XCTAssertEqual(store.pastAsks.map(\.kind), [.disagreements, .baseline, .thisMonth, .topic])
        XCTAssertEqual(store.pastAsks[3].topic, "agents")
        XCTAssertEqual(store.pastAsks[2].since, "2027-01-01")
        XCTAssertEqual(store.pastAsks[3].question, "")
    }

    func testShowingAPastAskDoesNotRunAnything() async {
        routeDefault()
        let store = makeStore()
        store.question = "Remember me"; store.ask(); await store.waitForAsk()
        let saved = store.pastAsks[0]
        store.clearQuestion()
        let before = runner.calls.count
        store.showPastAsk(saved.id)
        XCTAssertEqual(runner.calls.count, before)
        XCTAssertEqual(store.askState, .answered(saved.answer))
        XCTAssertEqual(store.question, "Remember me")
        XCTAssertTrue(store.showingSavedAnswer)
        XCTAssertEqual(events.all.last?.0, "library_history_used")
        XCTAssertEqual(events.all.last?.1["action"], "shown")
    }

    func testAskAgainRunsAndAddsAFreshEntry() async {
        routeDefault()
        let store = makeStore()
        store.question = "Again?"; store.ask(); await store.waitForAsk()
        store.digest(.baseline); await store.waitForAsk()
        let ask = store.pastAsks[1], digest = store.pastAsks[0]
        store.askAgain(ask.id); await store.waitForAsk()
        XCTAssertEqual(store.pastAsks.count, 3)
        XCTAssertEqual(store.pastAsks[0].question, "Again?")
        XCTAssertNotEqual(store.pastAsks[0].id, ask.id)
        XCTAssertTrue(store.pastAsks.contains { $0.id == ask.id })
        store.askAgain(digest.id); await store.waitForAsk()
        XCTAssertEqual(store.pastAsks.count, 4)
        XCTAssertEqual(store.pastAsks[0].kind, .baseline)
        XCTAssertEqual(runner.calls(starting: "ask").count, 2)
        XCTAssertEqual(runner.calls(starting: "digest").count, 2)
    }

    func testRemoveOneAndClearAll() async {
        routeDefault()
        let store = makeStore()
        store.question = "A"; store.ask(); await store.waitForAsk()
        store.question = "B"; store.ask(); await store.waitForAsk()
        store.removePastAsk(store.pastAsks[1].id)
        XCTAssertEqual(store.pastAsks.map(\.question), ["B"])
        store.clearPastAsks()
        XCTAssertTrue(store.pastAsks.isEmpty)
        store.clearPastAsks()
        let removed = events.all.filter { $0.0 == "library_history_removed" }
        XCTAssertEqual(removed.map { $0.1["scope"] }, ["one", "all"])
        XCTAssertEqual(removed.first?.1["entries_bucket"], "1-9")
    }

    func testHistorySurvivesAReopenAndShowsWithoutRunning() async {
        routeDefault()
        let file = historyFile()
        let a = makeStore(askHistory: file)
        a.question = "Keep me"; a.ask(); await a.waitForAsk()
        let answer = a.pastAsks[0].answer
        let calls = runner.calls.count
        let b = makeStore(askHistory: file)
        XCTAssertEqual(b.pastAsks.map(\.question), ["Keep me"])
        b.showPastAsk(b.pastAsks[0].id)
        XCTAssertEqual(b.askState, .answered(answer))
        XCTAssertEqual(runner.calls.count, calls)
    }

    func testHistoryEventsCarryOnlySafeProperties() async {
        routeDefault()
        let store = makeStore()
        store.question = "Secret question"; store.ask(); await store.waitForAsk()
        store.digest(.topic("secret-topic")); await store.waitForAsk()
        store.showPastAsk(store.pastAsks[1].id)
        store.askAgain(store.pastAsks[0].id); await store.waitForAsk()
        store.removePastAsk(store.pastAsks[0].id)
        store.clearQuestion()
        store.clearPastAsks()
        let allowed: Set<String> = ["had_answer", "action", "kind", "age_bucket", "scope", "entries_bucket"]
        let mine = events.all.filter { ["library_ask_cleared", "library_history_used", "library_history_removed"].contains($0.0) }
        XCTAssertGreaterThanOrEqual(mine.count, 5)
        for (_, props) in mine {
            XCTAssertTrue(Set(props.keys).isSubset(of: allowed))
            for v in props.values {
                XCTAssertNotEqual(v, "Secret question"); XCTAssertNotEqual(v, "secret-topic")
            }
        }

    }
    func testAnUnreadableSavedAnswerShowsAFailureAndAClearedHighlight() async throws {
        let file = historyFile()
        try FileManager.default.createDirectory(at: file.url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("{\"schema\":1,\"entries\":[{\"question\":\"old\"}]}".utf8).write(to: file.url)
        routeDefault()
        let store = makeStore(askHistory: file)
        let id = try XCTUnwrap(store.pastAsks.first?.id)
        store.showPastAsk(id)
        XCTAssertEqual(store.askState, .failed(LibraryText.savedAnswerUnreadable))
        XCTAssertEqual(store.shownPastAskID, id)
        XCTAssertTrue(store.showingSavedAnswer)
        XCTAssertTrue(runner.calls(starting: "ask").isEmpty)
        runner.handler = { _ in try await Task.sleep(nanoseconds: 5_000_000_000); return fixtureOutput("library-answer-ok.json") }
        store.question = "New"; store.ask()
        XCTAssertNil(store.shownPastAskID)
        store.stopAsking()
    }
}
