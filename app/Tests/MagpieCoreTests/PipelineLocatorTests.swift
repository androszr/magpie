import XCTest
@testable import MagpieCore

final class PipelineLocatorTests: XCTestCase {
    private var defaults: UserDefaults!
    private var suite = ""

    override func setUp() {
        suite = "magpie-test-\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suite)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suite)
    }

    func testEnvBeatsDefaults() {
        defaults.set("/from/defaults", forKey: "pipelineCommand")
        let got = PipelineLocator.resolve(environment: ["MAGPIE_BIN": "/from/env"], defaults: defaults, infoPlistPath: "/from/plist", sourceFile: "/r/app/Sources/MagpieCore/X.swift")
        XCTAssertEqual(got, "/from/env")
    }

    func testDefaultsBeatInfoPlist() {
        defaults.set("/from/defaults", forKey: "pipelineCommand")
        let got = PipelineLocator.resolve(environment: [:], defaults: defaults, infoPlistPath: "/from/plist", sourceFile: "/r/app/Sources/MagpieCore/X.swift")
        XCTAssertEqual(got, "/from/defaults")
    }

    func testInfoPlistBeatsSourcePath() {
        let got = PipelineLocator.resolve(environment: [:], defaults: defaults, infoPlistPath: "/from/plist", sourceFile: "/r/app/Sources/MagpieCore/X.swift")
        XCTAssertEqual(got, "/from/plist")
    }

    func testEmptyEnvValueIsIgnoredAndSourcePathIsLastResort() {
        let got = PipelineLocator.resolve(environment: ["MAGPIE_BIN": ""], defaults: defaults, infoPlistPath: "", sourceFile: "/r/app/Sources/MagpieCore/X.swift")
        XCTAssertEqual(got, "/r/bin/magpie")
    }

    func testPathExtensionPrependsWithoutDuplicates() {
        let env = PipelineLocator.environment(base: ["PATH": "/usr/bin:/opt/homebrew/bin:/bin", "KEEP": "1"], home: "/Users/me")
        let parts = env["PATH"]!.split(separator: ":").map(String.init)
        XCTAssertEqual(Array(parts.prefix(4)), ["/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin", "/Users/me/.local/bin"])
        XCTAssertEqual(Array(parts.suffix(2)), ["/usr/bin", "/bin"])
        XCTAssertEqual(parts.count, Set(parts).count)
        XCTAssertEqual(env["KEEP"], "1")
    }

    func testPathExtensionWithNoPath() {
        let env = PipelineLocator.environment(base: [:], home: "/Users/me")
        XCTAssertTrue(env["PATH"]!.hasPrefix("/opt/homebrew/bin:"))
    }
}
