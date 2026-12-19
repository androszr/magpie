import Foundation
import XCTest
@testable import MagpieCore

enum Fixture {
    static func url(_ name: String) -> URL {
        Bundle.module.resourceURL!.appendingPathComponent("Fixtures").appendingPathComponent(name)
    }
    static func data(_ name: String) -> Data { try! Data(contentsOf: url(name)) }
}

/// Parse a fixture and fold every event into a fresh job; optionally finish with an exit.
func replay(_ name: String, exit: Int32? = nil, signal: Bool = false) -> Job {
    var parser = JSONLinesParser()
    var job = Job(input: "https://example.com/x", inputKind: .link, createdAt: Date(timeIntervalSince1970: 1_700_000_000))
    var lines = parser.feed(Fixture.data(name))
    lines += parser.finish()
    for line in lines {
        if case .event(let event) = line { job = job.applying(event) }
    }
    if let exit = exit { job = job.finishing(exitCode: exit, terminatedBySignal: signal) }
    return job
}

func tempDir() -> URL {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("magpie-tests-\(UUID().uuidString)")
    try! FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}
