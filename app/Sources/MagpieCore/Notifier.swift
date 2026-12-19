import Foundation

/// Posts a Mac notification. The real one lives in the app target; tests record.
public protocol Notifier {
    func post(title: String, body: String, notePath: String?)
}

public struct SilentNotifier: Notifier {
    public init() {}
    public func post(title: String, body: String, notePath: String?) {}
}
