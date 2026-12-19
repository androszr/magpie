import Foundation

public enum AnalyticsValue: Equatable, ExpressibleByStringLiteral, ExpressibleByBooleanLiteral, ExpressibleByIntegerLiteral {
    case string(String)
    case bool(Bool)
    case int(Int)

    public init(stringLiteral value: String) { self = .string(value) }
    public init(booleanLiteral value: Bool) { self = .bool(value) }
    public init(integerLiteral value: Int) { self = .int(value) }

    var json: Any {
        switch self {
        case .string(let s): return s
        case .bool(let b): return b
        case .int(let i): return i
        }
    }
}

/// The app's one analytics wrapper: a local JSON Lines file, never the network.
public enum Analytics {
    private static let lock = NSLock()

    public static func track(_ event: String, _ props: [String: AnalyticsValue] = [:]) {
        let env = ProcessInfo.processInfo.environment
        if env["MAGPIE_ANALYTICS"] == "off" { return }
        let explicit = env["MAGPIE_ANALYTICS_FILE"].flatMap { $0.isEmpty ? nil : $0 }
        let underTest = env["XCTestConfigurationFilePath"] != nil || NSClassFromString("XCTestCase") != nil
        if underTest && explicit == nil { return }
        let path = explicit ?? defaultPath()
        write(event, props, to: URL(fileURLWithPath: path))
    }

    static func defaultPath() -> String {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Magpie/analytics/app-events.jsonl").path
    }

    static func write(_ event: String, _ props: [String: AnalyticsValue], to url: URL) {
        var safe: [String: Any] = [:]
        for (key, value) in props {
            if case .string(let s) = value, s.count > 64 { continue }
            safe[key] = value.json
        }
        let info = Bundle.main.infoDictionary ?? [:]
        let line: [String: Any] = [
            "event": event,
            "ts": ISO8601DateFormatter().string(from: Date()),
            "props": safe,
            "app": "magpie",
            "platform": "macos",
            "app_version": info["CFBundleShortVersionString"] as? String ?? "dev",
            "build": info["CFBundleVersion"] as? String ?? "0",
        ]
        guard var data = try? JSONSerialization.data(withJSONObject: line, options: [.sortedKeys]) else { return }
        data.append(0x0A)
        lock.lock(); defer { lock.unlock() }
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            if !FileManager.default.fileExists(atPath: url.path) {
                guard FileManager.default.createFile(atPath: url.path, contents: nil) else { return }
            }
            let handle = try FileHandle(forWritingTo: url)
            defer { try? handle.close() }
            try handle.seekToEnd()
            try handle.write(contentsOf: data)
        } catch {
            // Analytics must never disturb the app.
        }
    }
}
