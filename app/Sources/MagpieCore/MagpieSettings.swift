import Foundation

public let supportedBrowsers = ["firefox", "chrome", "safari"]

/// What the settings window shows, read from the pipeline's own settings command.
/// Every field has a default; unknown keys are ignored and never written back.
public struct MagpieSettings: Equatable {
    public var kbDir: String
    public var browser: String
    public var maxParallel: Int
    public var openWhenDone: Bool

    public static let defaultKbDir = "~/Magpie/Knowledge"

    public init(kbDir: String = MagpieSettings.defaultKbDir, browser: String = "chrome", maxParallel: Int = 2, openWhenDone: Bool = false) {
        self.kbDir = kbDir
        self.browser = browser
        self.maxParallel = min(4, max(1, maxParallel))
        self.openWhenDone = openWhenDone
    }

    public static func decode(_ data: Data) -> MagpieSettings {
        guard let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return MagpieSettings() }
        let kb = (object["kb_dir"] as? String).flatMap { $0.trimmingCharacters(in: .whitespaces).isEmpty ? nil : $0 } ?? defaultKbDir
        let browser = (object["browser"] as? String).flatMap { supportedBrowsers.contains($0) ? $0 : nil } ?? "chrome"
        var parallel = 2
        if let number = object["max_parallel"] as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() { parallel = number.intValue }
        let open = (object["open_when_done"] as? Bool) ?? false
        return MagpieSettings(kbDir: kb, browser: browser, maxParallel: parallel, openWhenDone: open)
    }

    /// The knowledge base folder with `~` expanded.
    public var kbURL: URL {
        URL(fileURLWithPath: (kbDir as NSString).expandingTildeInPath)
    }

    public static func setArguments(key: String, value: String) -> [String] {
        ["settings", "set", key, value]
    }

    public static func setArguments(key: String, value: Bool) -> [String] {
        setArguments(key: key, value: value ? "true" : "false")
    }

    public static func setArguments(key: String, value: Int) -> [String] {
        setArguments(key: key, value: String(value))
    }
}
