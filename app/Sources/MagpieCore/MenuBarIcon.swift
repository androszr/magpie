import Foundation

public let idleMenuBarSymbol = "bird"
public let busyMenuBarSymbol = "arrow.triangle.2.circlepath"

/// The SF Symbol for the top bar: the idle bird, or a busy look while anything works or waits.
public func menuBarSymbol(running: Int, queued: Int) -> String {
    running + queued > 0 ? busyMenuBarSymbol : idleMenuBarSymbol
}

/// The count shown beside the icon; empty at zero.
public func menuBarBadge(running: Int, queued: Int) -> String {
    let n = running + queued
    return n > 0 ? String(n) : ""
}
