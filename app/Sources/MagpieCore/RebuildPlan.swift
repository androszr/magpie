import Foundation

/// How "Rebuild & Restart" runs: build from the repo the bundle was built from, then,
/// once the app has quit, install the new bundle over the running one and reopen it.
/// Pure: it only computes paths and arguments; the app runs them.
public struct RebuildPlan: Equatable {
    public let repo: String
    public let buildScript: String
    public let installScript: String
    public let builtBundle: String
    public let logPath: String

    /// The repo comes from the bundle's `MagpieRepoPath`, else from `MagpiePipelinePath`
    /// (`<repo>/bin/magpie`). Nil when neither names a repo whose build script exists.
    public static func make(info: [String: Any], home: String = NSHomeDirectory(),
                            fileExists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }) -> RebuildPlan? {
        var repo = (info["MagpieRepoPath"] as? String) ?? ""
        if repo.isEmpty, let pipeline = info["MagpiePipelinePath"] as? String, !pipeline.isEmpty {
            var url = URL(fileURLWithPath: pipeline)
            url.deleteLastPathComponent()
            url.deleteLastPathComponent()
            repo = url.path
        }
        guard !repo.isEmpty else { return nil }
        let root = URL(fileURLWithPath: repo)
        let build = root.appendingPathComponent("scripts/build-app.sh").path
        let install = root.appendingPathComponent("scripts/install-app.sh").path
        guard fileExists(build), fileExists(install) else { return nil }
        return RebuildPlan(
            repo: root.path,
            buildScript: build,
            installScript: install,
            builtBundle: root.appendingPathComponent("build/Magpie.app").path,
            logPath: URL(fileURLWithPath: home).appendingPathComponent("Library/Logs/Magpie/rebuild.log").path
        )
    }

    /// Arguments for `/bin/bash` that build the new bundle into `build/Magpie.app`.
    public var buildArguments: [String] { [buildScript] }

    /// Arguments for `/bin/bash` that wait for `pid` to exit, put the built bundle at
    /// `destination` and open it.
    public func installArguments(waitPid pid: Int32, destination: String) -> [String] {
        [installScript, "--wait-pid", String(pid), "--from", builtBundle, "--to", destination, "--open"]
    }
}
