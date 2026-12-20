import Foundation

public struct CommandOutput: Equatable {
    public var status: Int32
    public var stdout: String
    public var stderr: String
    public var timedOut: Bool
    public var launched: Bool

    public init(status: Int32, stdout: String, stderr: String, timedOut: Bool = false, launched: Bool = true) {
        self.status = status
        self.stdout = stdout
        self.stderr = stderr
        self.timedOut = timedOut
        self.launched = launched
    }
}

/// Runs the pipeline's own short commands (`settings`, `kb`, `doctor`) and waits for them.
/// Call it off the main actor.
public struct PipelineCommand {
    public var run: (_ arguments: [String], _ timeout: TimeInterval) -> CommandOutput

    public init(run: @escaping (_ arguments: [String], _ timeout: TimeInterval) -> CommandOutput) {
        self.run = run
    }

    public static func live(
        environment: [String: String] = ProcessInfo.processInfo.environment,
        defaults: UserDefaults = .standard,
        infoPlistPath: String? = Bundle.main.object(forInfoDictionaryKey: "MagpiePipelinePath") as? String
    ) -> PipelineCommand {
        PipelineCommand { arguments, timeout in
            let command = PipelineLocator.resolve(environment: environment, defaults: defaults, infoPlistPath: infoPlistPath)
            guard FileManager.default.isExecutableFile(atPath: command) else {
                return CommandOutput(status: 127, stdout: "", stderr: "The reading command was not found.", launched: false)
            }
            let url = URL(fileURLWithPath: command)
            let process = Process()
            process.executableURL = url
            process.arguments = arguments
            process.environment = PipelineLocator.environment(base: environment)
            process.currentDirectoryURL = url.deletingLastPathComponent().deletingLastPathComponent()
            let out = Pipe(), err = Pipe()
            process.standardOutput = out
            process.standardError = err
            process.standardInput = FileHandle.nullDevice
            do { try process.run() } catch {
                return CommandOutput(status: 127, stdout: "", stderr: "Magpie could not start its reading command.", launched: false)
            }
            var outData = Data(), errData = Data()
            let group = DispatchGroup()
            group.enter(); group.enter()
            DispatchQueue.global().async { outData = out.fileHandleForReading.readDataToEndOfFile(); group.leave() }
            DispatchQueue.global().async { errData = err.fileHandleForReading.readDataToEndOfFile(); group.leave() }
            let flag = Flag()
            let pid = process.processIdentifier
            DispatchQueue.global().asyncAfter(deadline: .now() + timeout) {
                if process.isRunning { flag.set(); ProcessTree.terminateTree(pid: pid, grace: 1) }
            }
            process.waitUntilExit()
            group.wait()
            return CommandOutput(
                status: process.terminationStatus,
                stdout: String(decoding: outData, as: UTF8.self),
                stderr: String(decoding: errData, as: UTF8.self),
                timedOut: flag.value
            )
        }
    }

    private final class Flag: @unchecked Sendable {
        private let lock = NSLock()
        private var on = false
        func set() { lock.lock(); on = true; lock.unlock() }
        var value: Bool { lock.lock(); defer { lock.unlock() }; return on }
    }

    // MARK: settings and doctor

    public func loadSettings() -> MagpieSettings {
        let r = run(["settings", "get", "--json"], 15)
        guard r.status == 0 else { return MagpieSettings() }
        return MagpieSettings.decode(Data(r.stdout.utf8))
    }

    /// Returns the pipeline's one-line error, or nil when the change was saved.
    public func setSetting(arguments: [String]) -> String? {
        let r = run(arguments, 15)
        if r.status == 0 { return nil }
        return Self.errorLine(r, fallback: "Magpie could not save that setting.")
    }

    /// The last stderr line without its `error: ` prefix, or `fallback`.
    static func errorLine(_ r: CommandOutput, fallback: String) -> String {
        let line = r.stderr.split(separator: "\n").last.map(String.init) ?? ""
        let cleaned = line.hasPrefix("error: ") ? String(line.dropFirst(7)) : line
        return cleaned.isEmpty ? fallback : cleaned
    }

    // MARK: knowledge bases

    /// Every knowledge base and the current one; a failed command is AI Corporate at `kbDir` alone.
    public func loadBases(kbDir: String = MagpieSettings.defaultKbDir) -> KnowledgeBaseList {
        let r = run(KnowledgeBaseArguments.list, 15)
        guard r.status == 0 else { return .fallback(kbDir: kbDir) }
        return KnowledgeBaseList.decode(Data(r.stdout.utf8), kbDir: kbDir)
    }

    /// Each returns the pipeline's one-line error, or nil when the change was saved.
    public func changeBases(arguments: [String]) -> String? {
        let r = run(arguments, 15)
        if r.status == 0 { return nil }
        if r.timedOut { return "Magpie did not answer in time." }
        return Self.errorLine(r, fallback: "Magpie could not change the knowledge bases.")
    }

    public func useBase(id: String) -> String? { changeBases(arguments: KnowledgeBaseArguments.use(id: id)) }

    public func addBase(name: String, path: String?, about: String, topics: [String]) -> String? {
        changeBases(arguments: KnowledgeBaseArguments.add(name: name, path: path, about: about, topics: topics))
    }

    public func renameBase(id: String, name: String) -> String? {
        changeBases(arguments: KnowledgeBaseArguments.rename(id: id, name: name))
    }

    public func editBase(id: String, about: String?, topics: [String]?, path: String?) -> String? {
        changeBases(arguments: KnowledgeBaseArguments.edit(id: id, about: about, topics: topics, path: path))
    }

    public func removeBase(id: String) -> String? { changeBases(arguments: KnowledgeBaseArguments.remove(id: id)) }

    /// Opens Terminal on a Claude session that can read the knowledge base (`magpie terminal`).
    /// Returns the pipeline's one-line error, or nil when Terminal was opened.
    public func openTerminal() -> String? {
        let r = run(["terminal"], 30)
        if r.status == 0 { return nil }
        if r.timedOut { return "Magpie could not open Terminal in time." }
        let line = r.stderr.split(separator: "\n").last.map(String.init) ?? ""
        let cleaned = line.hasPrefix("error: ") ? String(line.dropFirst(7)) : line
        return cleaned.isEmpty ? "Magpie could not open Terminal." : cleaned
    }

    /// The full text of `magpie doctor` (output and errors) and how many tools it calls missing.
    public func doctorReport() -> (text: String, missingCount: Int) {
        let r = run(["doctor"], 30)
        var text = r.stdout
        if !r.stderr.isEmpty { text += (text.isEmpty ? "" : "\n") + r.stderr }
        if r.timedOut { text += "\nDoctor did not finish in 30 seconds." }
        let missing = r.stdout.split(separator: "\n").filter { $0.hasPrefix("MISSING") }.count
        return (text, missing)
    }
}
