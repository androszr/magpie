import Foundation

public enum PipelineLocator {
    /// MAGPIE_BIN, then the `pipelineCommand` default, then the bundle's `MagpiePipelinePath`,
    /// then the repo's `bin/magpie` derived from this source file's location.
    public static func resolve(environment: [String: String], defaults: UserDefaults, infoPlistPath: String?, sourceFile: String = #filePath) -> String {
        if let env = environment["MAGPIE_BIN"], !env.isEmpty { return env }
        if let d = defaults.string(forKey: "pipelineCommand"), !d.isEmpty { return d }
        if let p = infoPlistPath, !p.isEmpty { return p }
        var url = URL(fileURLWithPath: sourceFile)
        for _ in 0..<4 { url.deleteLastPathComponent() }
        return url.appendingPathComponent("bin/magpie").path
    }

    /// A Finder-launched app gets a bare PATH; put the usual tool folders in front.
    public static func environment(base: [String: String], home: String = NSHomeDirectory()) -> [String: String] {
        var env = base
        let front = ["/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin", home + "/.local/bin"]
        let existing = (base["PATH"] ?? "").split(separator: ":").map(String.init)
        var seen = Set<String>()
        var parts: [String] = []
        for p in front + existing where !p.isEmpty && !seen.contains(p) {
            seen.insert(p)
            parts.append(p)
        }
        env["PATH"] = parts.joined(separator: ":")
        return env
    }
}
