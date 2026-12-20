import XCTest
@testable import MagpieCore

final class LinkRouterTests: XCTestCase {
    private let kb = "/kb"
    private let note = "/kb/notes/a.md"
    private func route(_ t: String) -> LinkAction { LinkRouter.route(target: t, from: note, kbDir: kb) }

    func testWebLink() {
        XCTAssertEqual(route("https://example.com/x?y=1"), .openWeb(URL(string: "https://example.com/x?y=1")!))
        XCTAssertEqual(route("http://example.com"), .openWeb(URL(string: "http://example.com")!))
    }
    func testAnotherNote() { XCTAssertEqual(route("b.md"), .openNote("/kb/notes/b.md")) }
    func testTopicPage() { XCTAssertEqual(route("../topics/agents.md"), .filterTopic("agents")) }
    func testEntityPage() { XCTAssertEqual(route("../entities/vendor-anthropic.md"), .filterFact(kind: "vendor", slug: "anthropic")) }
    func testBaseline() { XCTAssertEqual(route("../baseline.md"), .openBaseline("/kb/baseline.md")) }
    func testSourceAndTranscript() {
        XCTAssertEqual(route("a.source.md"), .openSideFile("/kb/notes/a.source.md"))
        XCTAssertEqual(route("a.transcript.md"), .openSideFile("/kb/notes/a.transcript.md"))
    }
    func testOutsideTheKnowledgeBaseIsIgnored() {
        XCTAssertEqual(route("../../outside.md"), .ignore)
        XCTAssertEqual(route("../../../etc/passwd"), .ignore)
    }
    func testAbsolutePathIgnored() {
        XCTAssertEqual(route("/etc/passwd"), .ignore)
        XCTAssertEqual(route("~/x.md"), .ignore)
    }
    func testOtherSchemesIgnored() {
        XCTAssertEqual(route("file:///etc/passwd"), .ignore)
        XCTAssertEqual(route("javascript:alert(1)"), .ignore)
        XCTAssertEqual(route("magpie://x"), .ignore)
        XCTAssertEqual(route("mailto:a@b.c"), .ignore)
    }
    func testPercentEncodedNames() {
        XCTAssertEqual(route("my%20note.md"), .openNote("/kb/notes/my note.md"))
        XCTAssertEqual(route("..%2F..%2Foutside.md"), .ignore)
    }
    func testFragmentIsDroppedAndEmptyIgnored() {
        XCTAssertEqual(route("b.md#part"), .openNote("/kb/notes/b.md"))
        XCTAssertEqual(route(""), .ignore)
        XCTAssertEqual(route("   "), .ignore)
    }
    func testNonMarkdownAndOtherFoldersIgnored() {
        XCTAssertEqual(route("pic.jpg"), .ignore)
        XCTAssertEqual(route("../index.md"), .ignore)
    }

    func testSymlinkedKnowledgeBaseStillRoutesAndEscapesAreIgnored() throws {
        let root = tempDir()
        let real = root.appendingPathComponent("real")
        try FileManager.default.createDirectory(at: real.appendingPathComponent("notes"), withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: real.appendingPathComponent("topics"), withIntermediateDirectories: true)
        try "x".write(to: real.appendingPathComponent("notes/b.md"), atomically: true, encoding: .utf8)
        let link = root.appendingPathComponent("link")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: real)
        // the setting names the symlink, the pipeline reports the real path
        let realNote = real.appendingPathComponent("notes/a.md").path
        let action = LinkRouter.route(target: "b.md", from: realNote, kbDir: link.path)
        guard case .openNote(let p) = action else { return XCTFail("\(action)") }
        XCTAssertEqual(URL(fileURLWithPath: p).lastPathComponent, "b.md")
        XCTAssertEqual(LinkRouter.route(target: "../topics/x.md", from: realNote, kbDir: link.path), .filterTopic("x"))
        // a file inside the folder that is a symlink to somewhere else is not followed out
        try FileManager.default.createSymbolicLink(at: real.appendingPathComponent("notes/out.md"), withDestinationURL: URL(fileURLWithPath: "/etc/hosts"))
        XCTAssertEqual(LinkRouter.route(target: "out.md", from: realNote, kbDir: link.path), .ignore)
    }

    func testTranscriptPathResolvesTheSidecar() {
        XCTAssertEqual(LinkRouter.transcriptPath(frontValue: "x.transcript.md", notePath: "/kb/notes/x.md", kbDir: kb), "/kb/notes/x.transcript.md")
    }
    func testTranscriptPathNilForMissingOrBlank() {
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: nil, notePath: "/kb/notes/x.md", kbDir: kb))
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: "  ", notePath: "/kb/notes/x.md", kbDir: kb))
    }
    func testTranscriptPathNilForAnotherPage() {
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: "../baseline.md", notePath: "/kb/notes/x.md", kbDir: kb))
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: "x.source.md", notePath: "/kb/notes/x.md", kbDir: kb))
    }
    func testTranscriptPathNilWhenItEscapes() {
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: "/etc/x.transcript.md", notePath: "/kb/notes/x.md", kbDir: kb))
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: "../../x.transcript.md", notePath: "/kb/notes/x.md", kbDir: kb))
    }
    func testTranscriptPathNilForAWebLink() {
        XCTAssertNil(LinkRouter.transcriptPath(frontValue: "https://e.com/x.transcript.md", notePath: "/kb/notes/x.md", kbDir: kb))
    }
}
