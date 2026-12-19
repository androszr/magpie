import Foundation

/// Stops a pipeline run and every helper it started. The pipeline leads its own process
/// group, so one signal to the group reaches yt-dlp, ffmpeg, the transcriber and claude.
/// A cancel that lands before the group exists falls back to the single process.
public enum ProcessTree {
    @discardableResult
    static func signalTree(_ pid: pid_t, _ sig: Int32) -> Bool {
        if kill(-pid, sig) == 0 { return true }
        if errno == ESRCH { return kill(pid, sig) == 0 }
        return false
    }

    static func isAlive(_ pid: pid_t) -> Bool {
        if kill(-pid, 0) == 0 { return true }
        return kill(pid, 0) == 0
    }

    /// SIGTERM now; SIGKILL to whatever is left after `grace` seconds. Does not block.
    public static func terminateTree(pid: pid_t, grace: TimeInterval = 5) {
        guard pid > 1 else { return }
        signalTree(pid, SIGTERM)
        DispatchQueue.global().asyncAfter(deadline: .now() + grace) {
            if isAlive(pid) { signalTree(pid, SIGKILL) }
        }
    }

    /// The blocking form, for quitting: waits up to `grace` seconds, then SIGKILL.
    public static func terminateTreeAndWait(pid: pid_t, grace: TimeInterval = 2) {
        guard pid > 1 else { return }
        signalTree(pid, SIGTERM)
        let deadline = Date().addingTimeInterval(grace)
        while isAlive(pid), Date() < deadline { usleep(50_000) }
        if isAlive(pid) { signalTree(pid, SIGKILL) }
    }
}
