import XCTest
@testable import MagpieCore

final class RebuildPlanTests: XCTestCase {
    private let all: (String) -> Bool = { _ in true }

    func testRepoPathWins() {
        let plan = RebuildPlan.make(info: ["MagpieRepoPath": "/r/magpie", "MagpiePipelinePath": "/elsewhere/bin/magpie"],
                                    home: "/Users/me", fileExists: all)
        XCTAssertEqual(plan?.repo, "/r/magpie")
        XCTAssertEqual(plan?.buildScript, "/r/magpie/scripts/build-app.sh")
        XCTAssertEqual(plan?.builtBundle, "/r/magpie/build/Magpie.app")
        XCTAssertEqual(plan?.logPath, "/Users/me/Library/Logs/Magpie/rebuild.log")
    }

    func testFallsBackToPipelinePath() {
        let plan = RebuildPlan.make(info: ["MagpieRepoPath": "", "MagpiePipelinePath": "/r/magpie/bin/magpie"], fileExists: all)
        XCTAssertEqual(plan?.repo, "/r/magpie")
    }

    func testNilWithoutRepoOrScripts() {
        XCTAssertNil(RebuildPlan.make(info: [:], fileExists: all))
        XCTAssertNil(RebuildPlan.make(info: ["MagpiePipelinePath": ""], fileExists: all))
        XCTAssertNil(RebuildPlan.make(info: ["MagpieRepoPath": "/r/magpie"], fileExists: { $0.hasSuffix("build-app.sh") }))
    }

    func testArguments() {
        let plan = RebuildPlan.make(info: ["MagpieRepoPath": "/r/magpie"], fileExists: all)!
        XCTAssertEqual(plan.buildArguments, ["/r/magpie/scripts/build-app.sh"])
        XCTAssertEqual(plan.installArguments(waitPid: 42, destination: "/Applications/Magpie.app"),
                       ["/r/magpie/scripts/install-app.sh", "--wait-pid", "42", "--from", "/r/magpie/build/Magpie.app",
                        "--to", "/Applications/Magpie.app", "--open"])
    }
}
