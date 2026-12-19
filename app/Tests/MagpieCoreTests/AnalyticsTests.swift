import XCTest
@testable import MagpieCore

final class AnalyticsTests: XCTestCase {
    override func tearDown() {
        unsetenv("MAGPIE_ANALYTICS_FILE")
        unsetenv("MAGPIE_ANALYTICS")
    }

    func testWritesOneValidJSONLinePerCall() throws {
        let file = tempDir().appendingPathComponent("a/events.jsonl")
        setenv("MAGPIE_ANALYTICS_FILE", file.path, 1)
        Analytics.track("test_event", ["kind": "article", "n": 3, "flag": true])
        Analytics.track("test_event_two")
        let lines = try String(contentsOf: file).split(separator: "\n")
        XCTAssertEqual(lines.count, 2)
        let obj = try JSONSerialization.jsonObject(with: Data(lines[0].utf8)) as! [String: Any]
        XCTAssertEqual(obj["event"] as? String, "test_event")
        XCTAssertEqual(obj["app"] as? String, "magpie")
        XCTAssertEqual(obj["platform"] as? String, "macos")
        XCTAssertNotNil(obj["ts"])
        XCTAssertNotNil(obj["app_version"])
        XCTAssertNotNil(obj["build"])
        let props = obj["props"] as! [String: Any]
        XCTAssertEqual(props["kind"] as? String, "article")
        XCTAssertEqual(props["n"] as? Int, 3)
        XCTAssertEqual(props["flag"] as? Bool, true)
    }

    func testStringsLongerThan64AreDropped() throws {
        let file = tempDir().appendingPathComponent("events.jsonl")
        setenv("MAGPIE_ANALYTICS_FILE", file.path, 1)
        Analytics.track("test_event", ["long": .string(String(repeating: "x", count: 65)), "ok": "fine"])
        let obj = try JSONSerialization.jsonObject(with: Data(try String(contentsOf: file).utf8)) as! [String: Any]
        let props = obj["props"] as! [String: Any]
        XCTAssertNil(props["long"])
        XCTAssertEqual(props["ok"] as? String, "fine")
    }

    func testUnwritablePathDoesNotThrowOrCrash() {
        setenv("MAGPIE_ANALYTICS_FILE", "/dev/null/nope/events.jsonl", 1)
        Analytics.track("test_event", ["a": 1])
    }

    func testOffSwitchWritesNothing() {
        let file = tempDir().appendingPathComponent("events.jsonl")
        setenv("MAGPIE_ANALYTICS_FILE", file.path, 1)
        setenv("MAGPIE_ANALYTICS", "off", 1)
        Analytics.track("test_event")
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
    }
}
