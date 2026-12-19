import Foundation

public enum PipelineError: Error, Equatable {
    case pipelineMissing
    case launchFailed(String)
}

public final class PipelineHandle {
    private let action: () -> Void
    private let quitAction: (() -> Void)?
    /// `action` stops the run without blocking; `quitAction` (default: the same) is the blocking
    /// form used when the app quits.
    public init(_ action: @escaping () -> Void, quit quitAction: (() -> Void)? = nil) {
        self.action = action
        self.quitAction = quitAction
    }
    public func terminate() { action() }
    public func terminateForQuit() { (quitAction ?? action)() }
}

public protocol PipelineLaunching {
    /// `base`: the knowledge base's id, passed as `--base`; nil runs on the current one.
    func launch(input: String, base: String?, onEvent: @escaping (PipelineEvent) -> Void, onExit: @escaping (Int32, Bool, String) -> Void) throws -> PipelineHandle
}

extension PipelineLaunching {
    public func launch(input: String, onEvent: @escaping (PipelineEvent) -> Void, onExit: @escaping (Int32, Bool, String) -> Void) throws -> PipelineHandle {
        try launch(input: input, base: nil, onEvent: onEvent, onExit: onExit)
    }
}

/// `magpie ingest <input> --json [--base <id>]`.
public func ingestArguments(input: String, base: String?) -> [String] {
    ["ingest", input, "--json"] + (base.map { ["--base=\($0)"] } ?? [])
}

private final class Locked<T> {
    private let lock = NSLock()
    private var value: T
    init(_ value: T) { self.value = value }
    func with<R>(_ body: (inout T) -> R) -> R {
        lock.lock(); defer { lock.unlock() }
        return body(&value)
    }
}

/// Runs `bin/magpie ingest <input> --json [--base <id>]` as a child process.
public final class ProcessPipelineRunner: PipelineLaunching {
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

    public func launch(input: String, base: String?, onEvent: @escaping (PipelineEvent) -> Void, onExit: @escaping (Int32, Bool, String) -> Void) throws -> PipelineHandle {
        let command = PipelineLocator.resolve(environment: environment, defaults: defaults, infoPlistPath: infoPlistPath)
        guard FileManager.default.isExecutableFile(atPath: command) else { throw PipelineError.pipelineMissing }

        let commandURL = URL(fileURLWithPath: command)
        let repoRoot = commandURL.deletingLastPathComponent().deletingLastPathComponent()

        let process = Process()
        process.executableURL = commandURL
        process.arguments = ingestArguments(input: input, base: base)
        process.environment = PipelineLocator.environment(base: environment)
        process.currentDirectoryURL = repoRoot
        let out = Pipe(), err = Pipe()
        process.standardOutput = out
        process.standardError = err
        process.standardInput = FileHandle.nullDevice

        let parser = Locked(JSONLinesParser())
        let tail = Locked(Data())
        let eof = DispatchGroup()
        eof.enter(); eof.enter()
        let root = repoRoot.path

        func deliver(_ lines: [ParsedLine]) {
            for line in lines {
                guard case .event(var event) = line else { continue }
                if case .result(var r) = event, let p = r.notePath, !p.hasPrefix("/") {
                    r.notePath = URL(fileURLWithPath: p, relativeTo: URL(fileURLWithPath: root)).standardizedFileURL.path
                    event = .result(r)
                }
                onEvent(event)
            }
        }

        out.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                eof.leave()
                return
            }
            deliver(parser.with { $0.feed(data) })
        }
        err.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                eof.leave()
                return
            }
            tail.with { t in
                t.append(data)
                if t.count > 4096 { t = Data(t.suffix(4096)) }
            }
        }

        process.terminationHandler = { proc in
            DispatchQueue.global().async {
                // Read both pipes to EOF before reconciling, or a late result line is lost.
                _ = eof.wait(timeout: .now() + 3)
                out.fileHandleForReading.readabilityHandler = nil
                err.fileHandleForReading.readabilityHandler = nil
                deliver(parser.with { $0.finish() })
                let stderrTail = String(decoding: tail.with { $0 }, as: UTF8.self)
                onExit(proc.terminationStatus, proc.terminationReason == .uncaughtSignal, stderrTail)
            }
        }

        do {
            try process.run()
        } catch {
            out.fileHandleForReading.readabilityHandler = nil
            err.fileHandleForReading.readabilityHandler = nil
            throw PipelineError.launchFailed(String(describing: error))
        }
        let pid = process.processIdentifier
        return PipelineHandle(
            { if process.isRunning { ProcessTree.terminateTree(pid: pid) } },
            quit: { if process.isRunning { ProcessTree.terminateTreeAndWait(pid: pid) } }
        )
    }
}
