import AppKit
import MagpieCore
import UserNotifications

/// The real Mac notification poster. Only built when the app runs from a bundle, because the
/// notification centre raises an exception in an unbundled binary.
final class UserNotificationNotifier: NSObject, Notifier, UNUserNotificationCenterDelegate {
    private let opener: NoteOpening
    private var asked = false
    private var denied = false
    private let lock = NSLock()

    init(opener: NoteOpening) {
        self.opener = opener
        super.init()
        UNUserNotificationCenter.current().delegate = self
    }

    func post(title: String, body: String, notePath: String?) {
        let center = UNUserNotificationCenter.current()
        lock.lock()
        let firstTime = !asked
        asked = true
        let alreadyDenied = denied
        lock.unlock()
        guard !alreadyDenied else { return }
        let deliver = {
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = body
            content.sound = .default
            if let notePath = notePath { content.userInfo = ["note_path": notePath] }
            center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
        }
        if firstTime {
            center.requestAuthorization(options: [.alert, .sound]) { [weak self] granted, _ in
                guard let self = self else { return }
                if granted { deliver() } else { self.lock.lock(); self.denied = true; self.lock.unlock() }
            }
        } else {
            deliver()
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) {
        if let path = response.notification.request.content.userInfo["note_path"] as? String {
            DispatchQueue.main.async {
                self.opener.open(path: path)
                Analytics.track("note_opened", ["trigger": "notification"])
            }
        }
        completionHandler()
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification, withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }
}
