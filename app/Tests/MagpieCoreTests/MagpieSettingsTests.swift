import XCTest
@testable import MagpieCore

final class MagpieSettingsTests: XCTestCase {
    private func decode(_ json: String) -> MagpieSettings { MagpieSettings.decode(Data(json.utf8)) }

    func testEmptyObjectGivesDefaults() {
        let s = decode("{}")
        XCTAssertEqual(s, MagpieSettings(kbDir: "~/Magpie/Knowledge", browser: "chrome", maxParallel: 2, openWhenDone: false))
    }

    func testMissingOpenWhenDoneIsFalse() {
        XCTAssertFalse(decode(#"{"kb_dir":"/a","browser":"safari","max_parallel":3}"#).openWhenDone)
    }

    func testExtraKeysAreIgnored() {
        let s = decode(#"{"kb_dir":"/a","transcribe_model":"x","future":[1],"path":"/p","open_when_done":true}"#)
        XCTAssertEqual(s.kbDir, "/a")
        XCTAssertTrue(s.openWhenDone)
    }

    func testMaxParallelIsClamped() {
        XCTAssertEqual(decode(#"{"max_parallel":9}"#).maxParallel, 4)
        XCTAssertEqual(decode(#"{"max_parallel":0}"#).maxParallel, 1)
        XCTAssertEqual(decode(#"{"max_parallel":"lots"}"#).maxParallel, 2)
    }

    func testUnsupportedBrowserReadsAsChrome() {
        XCTAssertEqual(decode(#"{"browser":"edge"}"#).browser, "chrome")
        XCTAssertEqual(decode(#"{"browser":"firefox"}"#).browser, "firefox")
    }

    func testGarbageReadsAsDefaults() {
        XCTAssertEqual(MagpieSettings.decode(Data("not json".utf8)), MagpieSettings())
    }

    func testArgumentsForEachKey() {
        XCTAssertEqual(MagpieSettings.setArguments(key: "kb_dir", value: "/x/y"), ["settings", "set", "kb_dir", "/x/y"])
        XCTAssertEqual(MagpieSettings.setArguments(key: "browser", value: "safari"), ["settings", "set", "browser", "safari"])
        XCTAssertEqual(MagpieSettings.setArguments(key: "max_parallel", value: 3), ["settings", "set", "max_parallel", "3"])
        XCTAssertEqual(MagpieSettings.setArguments(key: "open_when_done", value: true), ["settings", "set", "open_when_done", "true"])
        XCTAssertEqual(MagpieSettings.setArguments(key: "open_when_done", value: false), ["settings", "set", "open_when_done", "false"])
    }

    func testCommandHelpersUseTheRunner() {
        var seen: [[String]] = []
        let command = PipelineCommand { args, _ in
            seen.append(args)
            if args == ["settings", "get", "--json"] { return CommandOutput(status: 0, stdout: #"{"max_parallel":3}"#, stderr: "") }
            return CommandOutput(status: 2, stdout: "", stderr: "error: invalid value for browser: edge\n")
        }
        XCTAssertEqual(command.loadSettings().maxParallel, 3)
        XCTAssertEqual(command.setSetting(arguments: ["settings", "set", "browser", "edge"]), "invalid value for browser: edge")
        XCTAssertEqual(seen.count, 2)
    }

    func testOpenTerminalRunsTheTerminalCommand() {
        var seen: [[String]] = []
        let ok = PipelineCommand { args, _ in seen.append(args); return CommandOutput(status: 0, stdout: "", stderr: "") }
        XCTAssertNil(ok.openTerminal())
        XCTAssertEqual(seen, [["terminal"]])
        let missing = PipelineCommand { _, _ in
            CommandOutput(status: 1, stdout: "", stderr: "error: the claude command was not found; install Claude Code first\n")
        }
        XCTAssertEqual(missing.openTerminal(), "the claude command was not found; install Claude Code first")
        let silent = PipelineCommand { _, _ in CommandOutput(status: 1, stdout: "", stderr: "") }
        XCTAssertEqual(silent.openTerminal(), "Magpie could not open Terminal.")
        let slow = PipelineCommand { _, _ in CommandOutput(status: 15, stdout: "", stderr: "", timedOut: true) }
        XCTAssertEqual(slow.openTerminal(), "Magpie could not open Terminal in time.")
    }
}
