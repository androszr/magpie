import Darwin
import Foundation

/// What a Library command printed and how it ended.
public struct LibraryOutput: Equatable {
    public var stdout: Data
    public var exitCode: Int32
    /// The last 4 KB of what the command wrote to stderr.
    public var stderrTail: String

    public init(stdout: Data, exitCode: Int32, stderrTail: String = "") {
        self.stdout = stdout
        self.exitCode = exitCode
        self.stderrTail = stderrTail
    }
}

public enum LibraryError: Error, Equatable {
    case pipelineMissing
    case commandFailed(String)
    case timedOut
}

public protocol LibraryCommandRunning {
    /// Runs `bin/magpie <arguments>` and returns when it exits. Cancelling the calling task
    /// stops the command and every helper it started.
    func run(_ arguments: [String]) async throws -> LibraryOutput
    /// Quit: stop every running command and wait briefly for them to go.
    func terminateAllForQuit()
}

extension LibraryCommandRunning {
    public func terminateAllForQuit() {}
}

/// Builds the argument lists for the commands the window runs. Never a shell string.
/// Every builder takes the knowledge base's id and puts `--base=<id>` right after the command
/// word, before any `--`; nil leaves it out (the pipeline's current knowledge base).
public enum LibraryArguments {
    private static func head(_ word: String, _ base: String?) -> [String] {
        [word] + (base.map { ["--base=\($0)"] } ?? [])
    }

    public static func search(words: [String], filters: LibraryFilters, limit: Int = 50, base: String? = nil) -> [String] {
        head("search", base) + filters.arguments() + ["--limit", String(limit), "--json", "--"] + words
    }

    public static func list(filters: LibraryFilters, sort: LibrarySort = .newest, limit: Int = 200, offset: Int = 0,
                            base: String? = nil) -> [String] {
        var a = head("list", base) + filters.arguments()
        if sort != .newest { a += ["--sort", sort.rawValue] }
        a += ["--limit", String(limit)]
        if offset > 0 { a += ["--offset", String(offset)] }
        return a + ["--json"]
    }

    public static let facets = ["facets", "--json"]

    public static func facets(base: String?) -> [String] { head("facets", base) + ["--json"] }

    public static func archive(path: String, keep: String, base: String? = nil) -> [String] {
        head("archive", base) + ["--keep", keep, "--json", "--", path]
    }

    public static func related(path: String, base: String? = nil) -> [String] { head("related", base) + [path, "--json"] }

    public static func ask(question: String, save: Bool, base: String? = nil) -> [String] {
        head("ask", base) + (save ? ["--save"] : []) + ["--json", "--", question]
    }

    public static func digest(_ mode: DigestMode, since: String, save: Bool, base: String? = nil) -> [String] {
        var a = head("digest", base)
        switch mode {
        case .topic(let slug): a += ["--topic", slug]
        case .thisMonth: a += ["--since", since]
        case .baseline: a += ["--baseline"]
        case .disagreements: a += ["--disagreements"]
        }
        if save { a.append("--save") }
        return a + ["--json"]
    }

    /// 15 s for the quick commands, 120 s for archiving (lock wait, moves, a rebuild), 330 s for the ones that call Claude.
    public static func timeout(for arguments: [String]) -> TimeInterval {
        let first = arguments.first ?? ""
        if ["ask", "digest"].contains(first) { return 330 }
        return first == "archive" ? 120 : 15
    }
}

public enum DigestMode: Equatable {
    case topic(String)
    case thisMonth
    case baseline
    case disagreements
}

/// Starts the pipeline's command in its own process group, so stopping it reaches Claude too.
public final class ProcessLibraryRunner: LibraryCommandRunning, @unchecked Sendable {
    private let environment: [String: String]
    private let defaults: UserDefaults
    private let infoPlistPath: String?

    public init(
        environment: [String: String] = ProcessInfo.processInfo.environment,
        defaults: UserDefaults = .standard,
        infoPlistPath: String? = Bundle.main.object(forInfoDictionaryKey: "MagpiePipelinePath") as? String
    ) {
        self.environment = environment
        self.defaults = defaults
        self.infoPlistPath = infoPlistPath
    }

    private let liveLock = NSLock()
    private var live: [ObjectIdentifier: LibraryProcessControl] = [:]

    private func track(_ c: LibraryProcessControl) { liveLock.lock(); live[ObjectIdentifier(c)] = c; liveLock.unlock() }
    private func untrack(_ c: LibraryProcessControl) { liveLock.lock(); live[ObjectIdentifier(c)] = nil; liveLock.unlock() }

    /// For quitting: SIGTERM to every running command's group at once, one shared grace period,
    /// then SIGKILL to whatever is left.
    public func terminateAllForQuit(grace: TimeInterval = 2) {
        liveLock.lock(); let all = Array(live.values); liveLock.unlock()
        let signalled = all.filter { $0.quitTerm() }
        let deadline = Date().addingTimeInterval(grace)
        while signalled.contains(where: { $0.stillAlive }), Date() < deadline { usleep(50_000) }
        for c in signalled { c.quitKill() }
    }

    public func run(_ arguments: [String]) async throws -> LibraryOutput {
        let command = PipelineLocator.resolve(environment: environment, defaults: defaults, infoPlistPath: infoPlistPath)
        guard FileManager.default.isExecutableFile(atPath: command) else { throw LibraryError.pipelineMissing }
        try Task.checkCancellation()
        let env = PipelineLocator.environment(base: environment)
        let timeout = LibraryArguments.timeout(for: arguments)
        let control = LibraryProcessControl()
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<LibraryOutput, Error>) in
                DispatchQueue.global().async {
                    self.track(control)
                    defer { self.untrack(control) }
                    do {
                        let result = try Self.spawnAndWait(command: command, arguments: arguments, environment: env,
                                                           timeout: timeout, control: control)
                        if control.wasCancelled { continuation.resume(throwing: CancellationError()) }
                        else if control.timedOut { continuation.resume(throwing: LibraryError.timedOut) }
                        else { continuation.resume(returning: result) }
                    } catch {
                        continuation.resume(throwing: error)
                    }
                }
            }
        } onCancel: {
            control.cancel()
        }
    }

    private static func spawnAndWait(command: String, arguments: [String], environment: [String: String],
                                     timeout: TimeInterval, control: LibraryProcessControl) throws -> LibraryOutput {
        var outFds: [Int32] = [0, 0], errFds: [Int32] = [0, 0]
        guard pipe(&outFds) == 0 else { throw LibraryError.commandFailed("Magpie could not start its command.") }
        guard pipe(&errFds) == 0 else {
            close(outFds[0]); close(outFds[1])
            throw LibraryError.commandFailed("Magpie could not start its command.")
        }
        // Close-on-exec on our ends so a command started at the same moment never inherits them.
        for fd in outFds + errFds { _ = fcntl(fd, F_SETFD, FD_CLOEXEC) }

        var actions: posix_spawn_file_actions_t? = nil
        posix_spawn_file_actions_init(&actions)
        defer { posix_spawn_file_actions_destroy(&actions) }
        posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_adddup2(&actions, outFds[1], 1)
        posix_spawn_file_actions_adddup2(&actions, errFds[1], 2)
        let root = URL(fileURLWithPath: command).deletingLastPathComponent().deletingLastPathComponent().path
        posix_spawn_file_actions_addchdir_np(&actions, root)

        var attributes: posix_spawnattr_t? = nil
        posix_spawnattr_init(&attributes)
        defer { posix_spawnattr_destroy(&attributes) }
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETPGROUP))
        posix_spawnattr_setpgroup(&attributes, 0)

        let argv: [UnsafeMutablePointer<CChar>?] = ([command] + arguments).map { strdup($0) } + [nil]
        let envp: [UnsafeMutablePointer<CChar>?] = environment.map { strdup("\($0.key)=\($0.value)") } + [nil]
        defer {
            for p in argv { free(p) }
            for p in envp { free(p) }
        }
        var pid: pid_t = 0
        let rc = posix_spawn(&pid, command, &actions, &attributes, argv, envp)
        close(outFds[1]); close(errFds[1])
        guard rc == 0 else {
            close(outFds[0]); close(errFds[0])
            throw LibraryError.commandFailed("Magpie could not start its command.")
        }
        if control.setPid(pid) { ProcessTree.terminateTree(pid: pid, grace: 3) }
        let timer = DispatchWorkItem { control.timeout() }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: timer)

        final class Box: @unchecked Sendable { var data = Data() }
        let outBox = Box(), errBox = Box()
        let group = DispatchGroup()
        let outHandle = FileHandle(fileDescriptor: outFds[0], closeOnDealloc: true)
        let errHandle = FileHandle(fileDescriptor: errFds[0], closeOnDealloc: true)
        group.enter(); group.enter()
        DispatchQueue.global().async { outBox.data = outHandle.readDataToEndOfFile(); group.leave() }
        DispatchQueue.global().async { errBox.data = errHandle.readDataToEndOfFile(); group.leave() }
        var status: Int32 = 0
        while waitpid(pid, &status, 0) < 0 && errno == EINTR {}
        timer.cancel()
        control.finish()   // the pid is reaped: nothing may signal it from here on
        // The command is gone, but a helper it left behind can hold the pipes open: stop the group.
        if kill(-pid, 0) == 0 { _ = kill(-pid, SIGTERM) }   // the group id outlives the leader while a helper runs
        group.wait()
        let code: Int32 = (status & 0x7f) == 0 ? (status >> 8) & 0xff : 128 + (status & 0x7f)
        let tail = String(decoding: errBox.data.suffix(4096), as: UTF8.self)
        return LibraryOutput(stdout: outBox.data, exitCode: code, stderrTail: tail)
    }
}

/// One running command: its pid and what has been asked of it. After `finish()` (the child is
/// reaped) cancel, timeout and quit do nothing, so a reused pid is never signalled.
final class LibraryProcessControl: @unchecked Sendable {
    private let lock = NSLock()
    private var pid: pid_t = 0
    private var finished = false
    private var cancelled = false
    private var timedOutFlag = false
    private let terminate: (pid_t) -> Void
    private let signalGroup: (pid_t, Int32) -> Void
    private let alive: (pid_t) -> Bool

    init(terminate: @escaping (pid_t) -> Void = { ProcessTree.terminateTree(pid: $0, grace: 3) },
         signalGroup: @escaping (pid_t, Int32) -> Void = { ProcessTree.signalTree($0, $1) },
         alive: @escaping (pid_t) -> Bool = { ProcessTree.isAlive($0) }) {
        self.terminate = terminate
        self.signalGroup = signalGroup
        self.alive = alive
    }

    /// Returns true when a cancel already arrived, so the caller stops the child at once.
    func setPid(_ p: pid_t) -> Bool {
        lock.lock(); defer { lock.unlock() }
        pid = p
        return cancelled
    }
    func finish() { lock.lock(); finished = true; pid = 0; lock.unlock() }

    private func livePid() -> pid_t? {
        lock.lock(); defer { lock.unlock() }
        return (!finished && pid > 1) ? pid : nil
    }
    func cancel() {
        lock.lock(); cancelled = true; lock.unlock()
        if let p = livePid() { terminate(p) }
    }
    func timeout() {
        lock.lock(); let fire = !finished; if fire { timedOutFlag = true }; lock.unlock()
        if fire, let p = livePid() { terminate(p) }
    }
    /// Quit, step one: SIGTERM to the group. False when there is nothing live to stop.
    func quitTerm() -> Bool {
        guard let p = livePid() else { return false }
        signalGroup(p, SIGTERM)
        return true
    }
    /// True while the child is not yet reaped and its group still exists.
    var stillAlive: Bool { livePid().map(alive) ?? false }
    /// Quit, step two: SIGKILL when the group survived the grace period.
    func quitKill() { if let p = livePid(), alive(p) { signalGroup(p, SIGKILL) } }
    var wasCancelled: Bool { lock.lock(); defer { lock.unlock() }; return cancelled }
    var timedOut: Bool { lock.lock(); defer { lock.unlock() }; return timedOutFlag }
}
