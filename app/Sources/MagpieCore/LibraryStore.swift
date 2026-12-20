import Foundation

public enum LibraryTab: String, Equatable { case browse, ask }

public enum ListState: Equatable {
    case idle
    case loading
    case loaded
    case empty
    case noKnowledgeBase
    case failed(String)
}

public enum AskState: Equatable {
    case idle
    case asking(startedAt: Date)
    case answered(AnswerResponse)
    case failed(String)
}

public enum LibraryText {
    public static let noKnowledgeBase = "Nothing filed yet. Paste a link in the menu-bar box."
    public static let pipelineMissing = "Magpie's command was not found. Open Doctor."
    public static let noMatches = "No notes match."
    public static let noRelated = "No related notes yet"
    public static let simpleSearch = "Simple search in use."
    public static let listFailed = "The library could not be read. Try again."
    public static let savedAnswerUnreadable = "This saved answer could not be read."
    public static let tooLong = "That question is too long. Keep it under 2,000 characters."

    public static let archiveButton = "Keep this one, archive the other"
    public static let archiveConfirmAction = "Archive the other note"
    public static let archiveConfirmMessage = "This note, its transcript, its pictures and its saved page move to the archive folder in your knowledge base. Nothing is deleted. The note you are reading stays as it is."
    public static func archiveConfirmTitle(_ title: String) -> String { "Archive \"\(title)\"?" }
    public static func archived(_ title: String) -> String { "\"\(title)\" is in the archive folder." }
    public static func archiveFailed(reason: String?) -> String {
        switch reason ?? "" {
        case "kb_busy": return "Magpie is busy filing a note. Try again in a moment."
        case "move_failed": return "Nothing was moved: a file could not be moved, so everything was put back."
        case "partly_moved": return "Some files were moved and some could not be put back. Nothing is lost: open the archive folder to see which."
        case "pipeline_missing": return pipelineMissing
        case "timed_out": return "Magpie took too long to answer. The list has been refreshed: if the other note is gone from it, it is in the archive folder."
        default: return "The note could not be archived."
        }
    }

    public static func askFailure(reason: String?, notCovered: [String]) -> String {
        switch reason ?? "" {
        case "nothing_retrieved":
            return "Nothing in the knowledge base matches this question."
        case "nothing_cited":
            return (["The notes do not answer this."] + notCovered).joined(separator: "\n")
        case "claude_failed":
            return "The Mac's Claude program could not be reached. Open Doctor."
        case "claude_limit":
            return "Claude's usage limit is reached; try again after it resets."
        default:
            return "Something went wrong. Try again."
        }
    }
}

public enum ArchiveState: Equatable {
    case idle
    case archiving(String)   // the row's path while it runs
    case archived(String)    // the sentence shown
    case failed(String)      // the sentence shown
}

/// The Library window's seam: everything it shows and does, with no AppKit. Every effect goes
/// through an injected seam; commands run off the main actor and only the latest reply lands.
@MainActor
public final class LibraryStore: ObservableObject {
    @Published public var query = "" { didSet { if query != oldValue { scheduleListing() } } }
    @Published public private(set) var filters = LibraryFilters()
    @Published public private(set) var sort: LibrarySort = .newest
    /// Filter sections whose "more" is open. Not saved.
    @Published public private(set) var expandedFacets: Set<String> = []
    @Published public private(set) var rows: [NoteRow] = []
    @Published public private(set) var total = 0
    @Published public private(set) var listState: ListState = .idle
    @Published public private(set) var loadingMore = false
    @Published public private(set) var backend = "fts"
    @Published public private(set) var facets = FacetsResponse()
    @Published public var tab: LibraryTab = .browse

    @Published public private(set) var selectedPath: String?
    @Published public private(set) var documentBlocks: [NoteBlock] = []
    @Published public private(set) var documentMessage: String?
    @Published public private(set) var documentTitle = ""
    @Published public private(set) var sourceLink: URL?
    /// The header card's content, derived on every open; nil when the note could not be read.
    @Published public private(set) var header: NoteHeader?
    @Published public private(set) var related: [RelatedRow] = []
    @Published public private(set) var relatedMessage: String?
    @Published public private(set) var canGoBack = false
    @Published public private(set) var highlightTerms: [String] = []
    @Published public private(set) var transcriptPath: String?
    @Published public private(set) var searchFocusRequested = false

    @Published public private(set) var archiveState: ArchiveState = .idle

    @Published public var question = ""
    @Published public var saveAnswer = false
    @Published public private(set) var askState: AskState = .idle
    @Published public private(set) var pastAsks: [AskHistoryEntry] = []
    @Published public private(set) var shownPastAskID: UUID?
    @Published public private(set) var showingSavedAnswer = false

    public private(set) var kbDir: String
    /// The knowledge base every command names with `--base`; nil until the window is configured
    /// (then the pipeline's current knowledge base is used).
    @Published public private(set) var baseId: String?

    private let runner: LibraryCommandRunning
    private let opener: NoteOpening
    private let readFile: (String) -> String?
    private let directoryExists: (String) -> Bool
    private let fileExists: (String) -> Bool
    private let sleeper: (UInt64) async throws -> Void
    private let openWeb: (URL) -> Void
    private let track: (String, [String: AnalyticsValue]) -> Void
    private let now: () -> Date
    private let defaults: UserDefaults?
    private let debounceNanos: UInt64
    private let askHistory: AskHistory?

    private var history: [String] = []
    private var listingGeneration = 0
    private var listingTask: Task<Void, Never>?
    private var selectionGeneration = 0
    private var selectionTask: Task<Void, Never>?
    private var facetsTask: Task<Void, Never>?
    private var archiveTask: Task<Void, Never>?
    private var askGeneration = 0
    private var askTask: Task<Void, Never>?
    private var opened = false
    private var currentKind = "other"

    nonisolated static let filtersKey = "libraryFilters"
    nonisolated static let sortKey = "librarySort"
    nonisolated static let maxDocumentBytes = 2_000_000

    public init(
        runner: LibraryCommandRunning,
        opener: NoteOpening,
        kbDir: String = MagpieSettings.defaultKbDir,
        readFile: @escaping (String) -> String? = LibraryStore.defaultRead,
        directoryExists: @escaping (String) -> Bool = LibraryStore.defaultDirectoryExists,
        fileExists: @escaping (String) -> Bool = LibraryStore.defaultFileExists,
        sleeper: @escaping (UInt64) async throws -> Void = { try await Task.sleep(nanoseconds: $0) },
        debounceNanos: UInt64 = 250_000_000,
        openWeb: @escaping (URL) -> Void = { _ in },
        track: @escaping (String, [String: AnalyticsValue]) -> Void = { Analytics.track($0, $1) },
        now: @escaping () -> Date = Date.init,
        defaults: UserDefaults? = nil,
        askHistory: AskHistory? = nil
    ) {
        self.runner = runner
        self.opener = opener
        self.kbDir = kbDir
        self.readFile = readFile
        self.directoryExists = directoryExists
        self.fileExists = fileExists
        self.sleeper = sleeper
        self.debounceNanos = debounceNanos
        self.openWeb = openWeb
        self.track = track
        self.now = now
        self.defaults = defaults
        self.askHistory = askHistory
        self.pastAsks = askHistory?.load() ?? []
        if let data = defaults?.data(forKey: Self.filtersKey), let saved = try? JSONDecoder().decode(LibraryFilters.self, from: data) {
            self.filters = saved
        }
        self.sort = LibrarySort.decode(defaults?.string(forKey: Self.sortKey))
    }

    nonisolated public static func defaultRead(_ path: String) -> String? {
        guard let handle = FileHandle(forReadingAtPath: path) else { return nil }
        defer { try? handle.close() }
        guard let data = try? handle.read(upToCount: maxDocumentBytes + 1), data.count <= maxDocumentBytes else { return nil }
        return String(data: data, encoding: .utf8)
    }

    nonisolated public static func defaultFileExists(_ path: String) -> Bool {
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: (path as NSString).expandingTildeInPath, isDirectory: &isDir) && !isDir.boolValue
    }

    nonisolated public static func defaultDirectoryExists(_ path: String) -> Bool {
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: (path as NSString).expandingTildeInPath, isDirectory: &isDir) && isDir.boolValue
    }

    // MARK: window life

    /// The window appeared, or the knowledge base it shows changed: browse and ask in `base`.
    /// Moving to another knowledge base forgets what belonged to the last one: the open note,
    /// its history, the filters and the answer. True when it changed.
    @discardableResult
    public func configure(base: KnowledgeBase) -> Bool {
        let changed = baseId != nil && baseId != base.id
        kbDir = base.path
        baseId = base.id
        guard changed else { return false }
        listingTask?.cancel(); selectionTask?.cancel(); facetsTask?.cancel()
        listingGeneration += 1; selectionGeneration += 1
        if isAsking { stopAsking() }
        askState = .idle
        history = []; canGoBack = false
        selectedPath = nil
        documentBlocks = []; documentMessage = nil; documentTitle = ""; sourceLink = nil
        related = []; relatedMessage = nil
        rows = []; total = 0; loadingMore = false
        facets = FacetsResponse()
        if !filters.isEmpty {
            filters = LibraryFilters()
            if let data = try? JSONEncoder().encode(filters) { defaults?.set(data, forKey: Self.filtersKey) }
        }
        return true
    }

    public func windowOpened() {
        if !opened {
            opened = true
            openedPending = true
        }
        reloadFacets()
        scheduleListing(immediate: true)
        // A close cancelled the related lookup: ask again so the spinner never hangs.
        if let path = selectedPath, related.isEmpty, relatedMessage?.isEmpty ?? true { loadRelated(path: path) }
    }

    /// The app calls this when an ingest finishes: new notes mean new counts and a new list.
    public func reload() {
        reloadFacets()
        scheduleListing(immediate: true)
    }

    /// Cancels every running command, with its helpers. Used when the app quits.
    public func shutdown() {
        listingTask?.cancel(); selectionTask?.cancel(); facetsTask?.cancel(); askTask?.cancel(); archiveTask?.cancel()
        runner.terminateAllForQuit()
    }

    /// The window closed: stop what is running (a question included) and forget that it was opened.
    public func windowClosed() {
        listingTask?.cancel(); selectionTask?.cancel(); facetsTask?.cancel()
        listingGeneration += 1; selectionGeneration += 1
        loadingMore = false
        if isAsking { stopAsking() }
        if listState == .loading { listState = .idle }
        fireOpenedIfPending()   // closed before the counts arrived: report what is known
        opened = false
    }

    private var openedPending = false
    private func fireOpenedIfPending() {
        guard openedPending else { return }
        openedPending = false
        track("library_opened", ["notes_bucket": .string(Self.bucket(facets.notes)), "backend": .string(backend)])
    }

    static func bucket(_ n: Int) -> String {
        switch n {
        case ...0: return "0"
        case 1...9: return "1-9"
        case 10...49: return "10-49"
        case 50...499: return "50-499"
        default: return "500+"
        }
    }

    // MARK: listing

    /// A link inside a note: the facet becomes exactly this one value (nil clears it).
    public func setFilter(_ facet: String, _ value: String?) {
        var next = filters
        next[facet] = value.map { [$0] } ?? []
        guard next != filters else { return }
        filters = next
        saveFilters()
        if !next[facet].isEmpty {
            track("library_filter_used", ["facet": .string(facet), "values_in_facet": .int(next[facet].count)])
        }
        scheduleListing()
    }

    /// A tick in the side column: adds the value to its facet, or removes it.
    public func toggleFilter(_ facet: String, _ value: String) {
        var next = filters
        next.toggle(facet, value)
        guard next != filters else { return }
        let added = next.contains(facet, value)
        filters = next
        saveFilters()
        if added {
            track("library_filter_used", ["facet": .string(facet), "values_in_facet": .int(next[facet].count)])
        }
        scheduleListing()
    }

    private func saveFilters() {
        if let data = try? JSONEncoder().encode(filters) { defaults?.set(data, forKey: Self.filtersKey) }
    }

    /// The sort only orders the plain list; a search stays best match first.
    public var sortApplies: Bool { query.split(whereSeparator: { $0.isWhitespace }).isEmpty }

    public func setSort(_ next: LibrarySort) {
        guard next != sort else { return }
        sort = next
        defaults?.set(next.rawValue, forKey: Self.sortKey)
        track("library_sorted", ["sort": .string(next.rawValue)])
        scheduleListing(immediate: true)
    }

    /// "Show N more" / "Show fewer" in one filter section.
    public func toggleExpanded(_ facet: String, hiddenCount: Int = 0) {
        if expandedFacets.contains(facet) {
            expandedFacets.remove(facet)
        } else {
            expandedFacets.insert(facet)
            track("library_facet_expanded", ["facet": .string(facet), "hidden_count": .int(hiddenCount)])
        }
    }

    public func clearFilters() {
        guard !filters.isEmpty else { return }
        filters = LibraryFilters()
        saveFilters()
        scheduleListing()
    }

    private func scheduleListing(immediate: Bool = false) {
        listingGeneration += 1
        loadingMore = false
        let generation = listingGeneration
        listingTask?.cancel()
        let pause = debounceNanos
        listingTask = Task { [weak self] in
            if !immediate, let self {
                try? await self.sleeper(pause)
            }
            guard !Task.isCancelled, let self, generation == self.listingGeneration else { return }
            await self.performListing(generation)
        }
    }

    /// For tests and callers that must wait for the list.
    public func waitForListing() async { await listingTask?.value }
    public func waitForSelection() async { await selectionTask?.value }
    public func waitForFacets() async { await facetsTask?.value }
    public func waitForAsk() async { await askTask?.value }
    public func waitForArchive() async { await archiveTask?.value }

    private func performListing(_ generation: Int) async {
        guard directoryExists(kbDir) else {
            rows = []; total = 0; listState = .noKnowledgeBase
            highlightTerms = []
            return
        }
        listState = .loading
        let words = query.split(whereSeparator: { $0.isWhitespace }).map(String.init)
        let searching = !words.isEmpty
        let arguments = searching
            ? LibraryArguments.search(words: words, filters: filters, base: baseId)
            : LibraryArguments.list(filters: filters, sort: sort, base: baseId)
        do {
            let out = try await runner.run(arguments)
            guard generation == listingGeneration else { return }
            if searching {
                guard out.exitCode <= 1, let reply = LibraryJSON.decode(SearchResponse.self, from: out.stdout) else {
                    return failList(nil)
                }
                backend = reply.backend
                highlightTerms = SearchHighlight.terms(query)
                apply(rows: reply.results.map(NoteRow.init), total: reply.results.count)
            } else {
                guard out.exitCode <= 1, let reply = LibraryJSON.decode(ListResponse.self, from: out.stdout) else {
                    return failList(nil)
                }
                backend = reply.backend
                highlightTerms = []
                apply(rows: reply.results.map(NoteRow.init), total: reply.total)
            }
        } catch is CancellationError {
            return
        } catch {
            guard generation == listingGeneration else { return }
            failList(error)
        }
    }

    /// The list shows the newest 200; more of the library is a press away, never silently cut.
    public var canLoadMore: Bool { listState == .loaded && rows.count < total }

    /// The next page of the plain list (searches return everything they found at once).
    public func loadMore() {
        guard canLoadMore, !loadingMore else { return }
        let generation = listingGeneration
        let arguments = LibraryArguments.list(filters: filters, sort: sort, offset: rows.count, base: baseId)
        loadingMore = true
        listingTask = Task { [weak self] in
            guard let self else { return }
            let out = try? await self.runner.run(arguments)
            guard generation == self.listingGeneration else { return }
            self.loadingMore = false
            guard let out, out.exitCode <= 1, let reply = LibraryJSON.decode(ListResponse.self, from: out.stdout) else { return }
            let known = Set(self.rows.map(\.path))
            self.rows += reply.results.map(NoteRow.init).filter { !known.contains($0.path) }
            self.total = reply.total
        }
    }

    private func apply(rows newRows: [NoteRow], total newTotal: Int) {
        rows = newRows
        total = newTotal
        listState = newRows.isEmpty ? .empty : .loaded
    }

    private func failList(_ error: Error?) {
        rows = []; total = 0
        if let error = error as? LibraryError, error == .pipelineMissing {
            listState = .failed(LibraryText.pipelineMissing)
        } else {
            listState = .failed(LibraryText.listFailed)
        }
    }

    /// The small note shown when the simple search is in use.
    public var simpleSearchNote: String? { backend == "scan" ? LibraryText.simpleSearch : nil }

    private func reloadFacets(then done: (@MainActor () -> Void)? = nil) {
        facetsTask?.cancel()
        facetsTask = Task { [weak self] in
            guard let self else { return }
            if let out = try? await self.runner.run(LibraryArguments.facets(base: self.baseId)), out.exitCode <= 1,
               let reply = LibraryJSON.decode(FacetsResponse.self, from: out.stdout) {
                self.facets = reply
                self.backend = reply.backend
            }
            // A superseded reload stays silent; the one that replaced it reports.
            if !Task.isCancelled { self.fireOpenedIfPending(); done?() }
        }
    }

    // MARK: reading a note

    /// A row clicked in the list.
    public func select(_ row: NoteRow) {
        open(path: row.path, via: query.trimmingCharacters(in: .whitespaces).isEmpty ? "browse" : "search", push: true, kindHint: row.kind)
    }

    /// The up and down arrow keys in the list: one row on, stopping at either end.
    public func selectAdjacent(_ offset: Int) {
        guard !rows.isEmpty, offset != 0 else { return }
        let target: Int
        if let path = selectedPath, let index = rows.firstIndex(where: { $0.path == path }) {
            target = index + offset
        } else if offset > 0 {
            target = 0
        } else {
            return
        }
        guard rows.indices.contains(target), rows[target].path != selectedPath else { return }
        select(rows[target])
    }

    /// Opens the note's original in the browser and counts it (which button, never the address).
    public func openSource(placement: String) {
        guard let url = sourceLink else { return }
        openWeb(url)
        track("library_source_opened", ["placement": .string(placement == "toolbar" ? "toolbar" : "header"), "kind": .string(currentKind)])
    }

    public func openRelated(_ row: RelatedRow) { open(path: row.path, via: "related", push: true) }

    /// A filed note shown from outside the window — the popover's Open, a
    /// notification, the auto-open after an ingest: Browse, on that note.
    /// Opening it here is instant; handing a `.md` to the Mac's default app
    /// could cold-start Xcode, which took longer than the click's patience.
    public func show(path: String) {
        tab = .browse
        open(path: path, via: "job", push: true)
    }

    public func openCitation(_ source: AnswerSource) {
        guard !source.path.isEmpty else { return }
        tab = .browse
        open(path: source.path, via: "citation", push: true)
    }

    public func openTranscript() {
        guard let t = transcriptPath else { return }
        open(path: t, via: "transcript", push: true)
    }

    public func requestSearchFocus() {
        let from = tab == .ask ? "ask" : "browse"
        tab = .browse
        searchFocusRequested = true
        track("library_search_focused", ["from_tab": .string(from)])
    }

    public func searchFocusHandled() { searchFocusRequested = false }

    public func frameEnlarged(inEveryFrame: Bool, galleryCount: Int) {
        track("library_frame_enlarged", ["section": .string(inEveryFrame ? "every_frame" : "body"), "frames_bucket": .string(Self.bucket(galleryCount))])
    }

    public func goBack() {
        guard let previous = history.popLast() else { return }
        canGoBack = !history.isEmpty
        open(path: previous, via: "back", push: false)
    }

    private func open(path: String, via: String, push: Bool, kindHint: String = "") {
        if push, let current = selectedPath, current != path {
            history.append(current)
            if history.count > 100 { history.removeFirst() }
        }
        canGoBack = !history.isEmpty
        selectedPath = path
        if !isArchiving { archiveState = .idle }
        related = []; relatedMessage = nil
        documentBlocks = []; documentMessage = nil; sourceLink = nil; transcriptPath = nil; header = nil
        documentTitle = URL(fileURLWithPath: path).deletingPathExtension().lastPathComponent

        var kind = "other"
        var highlighted = false
        if let text = readFile(path) {
            let blocks = NoteDocument.parse(text)
            let front = NoteDocument.frontMatter(text)
            documentBlocks = blocks
            if let h = blocks.first(where: { if case .heading(1, _) = $0 { return true } else { return false } }),
               case .heading(_, let inlines) = h { documentTitle = NoteDocument.plainText(inlines) }
            if let source = front["source"], let url = URL(string: source), ["http", "https"].contains(url.scheme?.lowercased() ?? "") {
                sourceLink = url
            }
            kind = Self.classify(path: path, front: front, hint: kindHint)
            header = NoteHeader.make(text: text, path: path, kind: kind)
            if let t = LinkRouter.transcriptPath(frontValue: front["transcript"], notePath: path, kbDir: kbDir), fileExists(t) { transcriptPath = t }
            highlighted = SearchHighlight.containsMatch(blocks, terms: highlightTerms)
        } else {
            documentMessage = "This note could not be read."
        }
        currentKind = kind
        track("library_note_opened", ["via": .string(via), "kind": .string(kind), "highlighted": .bool(highlighted)])

        loadRelated(path: path)
    }

    private func loadRelated(path: String) {
        selectionGeneration += 1
        let generation = selectionGeneration
        selectionTask?.cancel()
        selectionTask = Task { [weak self] in
            guard let self else { return }
            do {
                let out = try await self.runner.run(LibraryArguments.related(path: path, base: self.baseId))
                guard generation == self.selectionGeneration else { return }
                let reply = out.exitCode <= 1 ? LibraryJSON.decode(RelatedResponse.self, from: out.stdout) : nil
                if let reply, reply.error == nil, !reply.results.isEmpty {
                    self.related = Array(reply.results.prefix(8))
                } else {
                    self.relatedMessage = LibraryText.noRelated
                }
            } catch is CancellationError {
                return
            } catch {
                guard generation == self.selectionGeneration else { return }
                self.relatedMessage = LibraryText.noRelated
            }
        }
    }

    static func classify(path: String, front: [String: String], hint: String) -> String {
        if URL(fileURLWithPath: path).lastPathComponent == "baseline.md" { return "baseline" }
        for candidate in [front["kind"] ?? "", hint] where ["article", "video", "baseline"].contains(candidate) { return candidate }
        if front["youtube_id"] != nil { return "video" }
        if front["source"] != nil { return "article" }
        return "other"
    }

    // MARK: archiving a duplicate

    public var isArchiving: Bool { if case .archiving = archiveState { return true } else { return false } }

    /// "Keep this one, archive the other": the open note stays, the duplicate row's note moves to the archive.
    /// Selecting, opening or closing the window does not cancel it; only quitting does.
    public func archiveDuplicate(_ row: RelatedRow) {
        guard row.duplicate, let kept = selectedPath, row.path != kept, !isArchiving else { return }
        archiveState = .archiving(row.path)
        let arguments = LibraryArguments.archive(path: row.path, keep: kept, base: baseId)
        archiveTask = Task { [weak self] in
            guard let self else { return }
            do {
                let out = try await self.runner.run(arguments)
                guard let reply = LibraryJSON.decode(ArchiveResponse.self, from: out.stdout) else {
                    return self.archiveEnded(row, kept: kept, error: "unknown")
                }
                if out.exitCode == 0, reply.archived != nil, reply.error == nil {
                    self.archiveSucceeded(row, kept: kept)
                } else {
                    self.archiveEnded(row, kept: kept, error: reply.error ?? "unknown")
                }
            } catch is CancellationError {
                self.archiveState = .idle
            } catch LibraryError.pipelineMissing {
                self.archiveEnded(row, kept: kept, error: "pipeline_missing")
            } catch LibraryError.timedOut {
                self.archiveEnded(row, kept: kept, error: "timed_out")
            } catch {
                self.archiveEnded(row, kept: kept, error: "unknown")
            }
        }
    }

    public func archiveDeclined() {
        track("library_duplicate_archived", ["status": "declined", "reason": "none"])
    }

    private func archiveSucceeded(_ row: RelatedRow, kept: String) {
        related.removeAll { $0.path == row.path }
        history.removeAll { $0 == row.path }
        canGoBack = !history.isEmpty
        // The person opened the duplicate while it moved: go back to the note they kept.
        if selectedPath == row.path {
            if history.last == kept { history.removeLast() }
            canGoBack = !history.isEmpty
            open(path: kept, via: "back", push: false)
        }
        archiveState = selectedPath == kept ? .archived(LibraryText.archived(row.displayTitle)) : .idle
        track("library_duplicate_archived", ["status": "archived", "reason": "none"])
        reload()
        if selectedPath == kept { loadRelated(path: kept) }
    }

    private func archiveEnded(_ row: RelatedRow, kept: String, error: String) {
        let known = ["kb_busy", "move_failed", "partly_moved", "no_such_note", "not_a_note", "same_note", "pipeline_missing", "timed_out"]
        let reason = known.contains(error) ? error : "unknown"
        archiveState = selectedPath == kept ? .failed(LibraryText.archiveFailed(reason: reason)) : .idle
        track("library_duplicate_archived", ["status": "failed", "reason": .string(reason)])
        if reason == "partly_moved" || reason == "timed_out" {
            reload()
            if selectedPath == kept { loadRelated(path: kept) }
        }
    }

    // MARK: links

    public func handleLink(_ target: String) {
        guard let from = selectedPath else {
            if case .openWeb(let url) = LinkRouter.route(target: target, from: kbDir + "/notes/x.md", kbDir: kbDir) { openWeb(url) }
            return
        }
        apply(LinkRouter.route(target: target, from: from, kbDir: kbDir))
    }

    public func apply(_ action: LinkAction) {
        switch action {
        case .openNote(let p), .openBaseline(let p), .openSideFile(let p):
            open(path: p, via: "link", push: true)
        case .filterTopic(let slug):
            tab = .browse
            setFilter("topic", slug)
        case .filterFact(let kind, let slug):
            guard ["vendor", "model", "tool", "tag"].contains(kind) else { return }
            tab = .browse
            let match = facets.facets(for: kind).first { Self.slugify($0.value) == slug }
            setFilter(kind, match?.value ?? slug.replacingOccurrences(of: "-", with: " "))
        case .openWeb(let url):
            openWeb(url)
        case .ignore:
            break
        }
    }

    static func slugify(_ s: String) -> String {
        var out = "", lastDash = true
        for ch in s.lowercased().unicodeScalars {
            if ch.isASCII, CharacterSet.alphanumerics.contains(ch) { out.unicodeScalars.append(ch); lastDash = false }
            else if !lastDash { out.append("-"); lastDash = true }
        }
        return out.hasSuffix("-") ? String(out.dropLast()) : out
    }

    /// The note's own file, for "Open in editor".
    public func openSelectedInEditor() {
        if let p = selectedPath, p.lowercased().hasSuffix(".md") { opener.open(path: p) }
    }

    // MARK: asking

    public var isAsking: Bool { if case .asking = askState { return true } else { return false } }

    /// Return in the question box.
    public func ask() {
        let text = question.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isAsking else { return }
        guard text.count <= 2000 else { askState = .failed(LibraryText.tooLong); return }
        run(arguments: LibraryArguments.ask(question: text, save: saveAnswer, base: baseId), mode: "ask",
            pending: PendingAsk(kind: .ask, question: text, topic: nil, since: nil))
    }

    public func digest(_ mode: DigestMode) {
        guard !isAsking else { return }
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-01"
        let since = f.string(from: now())
        var topic: String?
        if case .topic(let slug) = mode { topic = slug }
        var sinceKept: String?
        if case .thisMonth = mode { sinceKept = since }
        run(arguments: LibraryArguments.digest(mode, since: since, save: saveAnswer, base: baseId), mode: "digest",
            pending: PendingAsk(kind: AskHistoryKind(mode), question: "", topic: topic, since: sinceKept))
    }

    // MARK: clearing and history

    public var canClear: Bool { !isAsking && (!question.isEmpty || askState != .idle) }

    public func clearQuestion() {
        guard !isAsking else { return }
        let hadAnswer = askState != .idle
        question = ""
        askState = .idle
        shownPastAskID = nil
        showingSavedAnswer = false
        track("library_ask_cleared", ["had_answer": .bool(hadAnswer)])
    }

    public func showPastAsk(_ id: UUID) {
        guard !isAsking, let entry = pastAsks.first(where: { $0.id == id }) else { return }
        askState = entry.answer.status == "ok" ? .answered(entry.answer) : .failed(LibraryText.savedAnswerUnreadable)
        question = entry.question
        shownPastAskID = id
        showingSavedAnswer = true
        trackHistoryUse("shown", entry)
    }

    public func askAgain(_ id: UUID) {
        guard !isAsking, let entry = pastAsks.first(where: { $0.id == id }), entry.canAskAgain else { return }
        trackHistoryUse("asked_again", entry)
        if let mode = entry.digestMode {
            digest(mode)
        } else {
            question = entry.question
            ask()
        }
    }

    public func removePastAsk(_ id: UUID) {
        guard pastAsks.contains(where: { $0.id == id }) else { return }
        let before = pastAsks.count
        pastAsks.removeAll { $0.id == id }
        askHistory?.save(pastAsks)
        if shownPastAskID == id { shownPastAskID = nil; showingSavedAnswer = false }
        track("library_history_removed", ["scope": "one", "entries_bucket": .string(Self.historyCountBucket(before))])
    }

    public func clearPastAsks() {
        guard !pastAsks.isEmpty else { return }
        let before = pastAsks.count
        pastAsks = []
        askHistory?.save(pastAsks)
        shownPastAskID = nil
        showingSavedAnswer = false
        track("library_history_removed", ["scope": "all", "entries_bucket": .string(Self.historyCountBucket(before))])
    }

    private func trackHistoryUse(_ action: String, _ entry: AskHistoryEntry) {
        let kind = AskHistoryKind.known.contains(entry.kind) ? entry.kind.rawValue : "other"
        track("library_history_used", ["action": .string(action), "kind": .string(kind),
                                       "age_bucket": .string(Self.historyAgeBucket(from: entry.askedAt, to: now()))])
    }

    nonisolated static func historyAgeBucket(from: Date, to: Date) -> String {
        let age = to.timeIntervalSince(from)
        switch age {
        case ..<3600: return "lt1h"
        case ..<86_400: return "lt1d"
        case ..<(7 * 86_400): return "lt7d"
        case ..<(30 * 86_400): return "lt30d"
        default: return "older"
        }
    }

    nonisolated static func historyCountBucket(_ n: Int) -> String {
        switch n {
        case ...0: return "0"
        case 1...9: return "1-9"
        case 10...49: return "10-49"
        default: return "50+"
        }
    }

    public func stopAsking() {
        guard isAsking else { return }
        askGeneration += 1
        askTask?.cancel()
        askState = .idle
        track("library_asked", ["mode": .string(lastMode), "status": "cancelled", "reason": "none", "sources_cited": 0,
                                "saved": false, "duration_ms": .int(elapsedMs())])
    }

    private var lastMode = "ask"
    private var askStarted = Date()
    private func elapsedMs() -> Int { max(0, Int(now().timeIntervalSince(askStarted) * 1000)) }

    struct PendingAsk {
        let kind: AskHistoryKind
        let question: String
        let topic: String?
        let since: String?
    }

    private func run(arguments: [String], mode: String, pending: PendingAsk) {
        askGeneration += 1
        showingSavedAnswer = false
        shownPastAskID = nil
        let generation = askGeneration
        lastMode = mode
        askStarted = now()
        askState = .asking(startedAt: askStarted)
        askTask?.cancel()
        askTask = Task { [weak self] in
            guard let self else { return }
            do {
                let out = try await self.runner.run(arguments)
                guard generation == self.askGeneration else { return }
                self.finish(out, mode: mode, pending: pending)
            } catch is CancellationError {
                return
            } catch {
                guard generation == self.askGeneration else { return }
                let missing = (error as? LibraryError) == .pipelineMissing
                self.askState = .failed(missing ? LibraryText.pipelineMissing : LibraryText.askFailure(reason: nil, notCovered: []))
                self.track("library_asked", ["mode": .string(mode), "status": "failed", "reason": "invalid_output",
                                             "sources_cited": 0, "saved": false, "duration_ms": .int(self.elapsedMs())])
            }
        }
    }

    private func finish(_ out: LibraryOutput, mode: String, pending: PendingAsk) {
        guard out.exitCode <= 1, let reply = LibraryJSON.decode(AnswerResponse.self, from: out.stdout) else {
            askState = .failed(LibraryText.askFailure(reason: nil, notCovered: []))
            track("library_asked", ["mode": .string(mode), "status": "failed", "reason": "invalid_output", "sources_cited": 0,
                                    "saved": false, "duration_ms": .int(elapsedMs())])
            return
        }
        let ok = reply.status == "ok" && out.exitCode == 0
        var reason = "none"
        if ok {
            askState = .answered(reply)
            let entry = AskHistoryEntry(kind: pending.kind, question: pending.question, topic: pending.topic,
                                        since: pending.since, askedAt: now(), answer: reply)
            pastAsks = Array(([entry] + pastAsks).prefix(AskHistory.cap))
            askHistory?.save(pastAsks)
            shownPastAskID = entry.id
            showingSavedAnswer = false
        } else {
            let known = ["nothing_retrieved", "claude_failed", "claude_limit", "invalid_output", "nothing_cited"]
            reason = known.contains(reply.error ?? "") ? reply.error! : "invalid_output"
            askState = .failed(LibraryText.askFailure(reason: reply.error, notCovered: reply.notCovered))
        }
        track("library_asked", ["mode": .string(mode), "status": .string(ok ? "ok" : "failed"), "reason": .string(reason),
                                "sources_cited": .int(ok ? reply.citedCount : 0), "saved": .bool(ok && reply.savedPath != nil),
                                "duration_ms": .int(elapsedMs())])
    }
}
