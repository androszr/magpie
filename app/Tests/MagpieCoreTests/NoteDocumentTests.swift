import XCTest
@testable import MagpieCore

final class NoteDocumentTests: XCTestCase {
    private func text(_ s: String) -> Inline { .text(s) }

    func testFrontMatterDropped() {
        XCTAssertEqual(NoteDocument.parse("---\ntitle: x\n---\nHello"), [.paragraph(inlines: [text("Hello")])])
    }

    func testMarkerCommentLinesDroppedInnerTextKept() {
        let blocks = NoteDocument.parse("<!-- magpie:topics:start v=1 -->\nTopics here\n<!-- magpie:topics:end -->")
        XCTAssertEqual(blocks, [.paragraph(inlines: [text("Topics here")])])
    }

    func testHeadingLevels() {
        XCTAssertEqual(NoteDocument.parse("# A\n## B\n### C"), [
            .heading(level: 1, inlines: [text("A")]), .heading(level: 2, inlines: [text("B")]), .heading(level: 3, inlines: [text("C")]),
        ])
    }

    func testEveryFrameBulletBecomesItsLabelThenThePicture() {
        XCTAssertEqual(NoteDocument.parse("## Every frame\n\n- **[00:03]** ![00:03](talk-frames/f001.jpg)\n- ![00:06](talk-frames/f002.jpg)"), [
            .heading(level: 2, inlines: [text("Every frame")]),
            .bullet(inlines: [.bold("[00:03]")]), .image(alt: "00:03", target: "talk-frames/f001.jpg"),
            .image(alt: "00:06", target: "talk-frames/f002.jpg"),
        ])
    }

    func testSplitFramesLiftsOnlyTheEveryFrameSection() {
        let blocks = NoteDocument.parse("## Summary\nHi\n## Every frame\n- **[00:03]** ![00:03](t/f1.jpg)\n## Topics\nA")
        let split = NoteDocument.splitFrames(blocks)
        XCTAssertEqual(split.body, [
            .heading(level: 2, inlines: [text("Summary")]), .paragraph(inlines: [text("Hi")]),
            .heading(level: 2, inlines: [text("Topics")]), .paragraph(inlines: [text("A")]),
        ])
        XCTAssertEqual(split.frames, [.bullet(inlines: [.bold("[00:03]")]), .image(alt: "00:03", target: "t/f1.jpg")])
    }

    func testSplitFrameIndicesKeepPositionsInTheWholeNote() {
        let blocks = NoteDocument.parse("## Summary\nHi\n## Every frame\n![a](t/a.jpg)\n![b](t/b.jpg)\n## Topics\nA")
        let split = NoteDocument.splitFrameIndices(blocks)
        XCTAssertEqual(split.body, [0, 1, 5, 6])
        XCTAssertEqual(split.frames, [3, 4])
    }

    func testSplitFramesLeavesAnArticleWhole() {
        let blocks = NoteDocument.parse("## Summary\nHi\n## Key points\n- One")
        let split = NoteDocument.splitFrames(blocks)
        XCTAssertEqual(split.body, blocks)
        XCTAssertTrue(split.frames.isEmpty)
    }

    func testSplitFramesAtTheEndRunsToTheLastBlock() {
        let split = NoteDocument.splitFrames(NoteDocument.parse("## A\n## Every frame\n![x](t/f.jpg)"))
        XCTAssertEqual(split.body, [.heading(level: 2, inlines: [text("A")])])
        XCTAssertEqual(split.frames, [.image(alt: "x", target: "t/f.jpg")])
    }

    func testBulletWithAPictureMidLineStaysText() {
        XCTAssertEqual(NoteDocument.parse("- see ![a](b.jpg) here"),
                       [.bullet(inlines: [text("see !"), .link(label: "a", target: "b.jpg"), text(" here")])])
    }

    func testBullets() {
        XCTAssertEqual(NoteDocument.parse("- one\n* two"), [.bullet(inlines: [text("one")]), .bullet(inlines: [text("two")])])
    }

    func testParagraphsSplitOnBlankLines() {
        XCTAssertEqual(NoteDocument.parse("a\nb\n\nc"), [.paragraph(inlines: [text("a b")]), .paragraph(inlines: [text("c")])])
    }

    func testBoldItalicCode() {
        XCTAssertEqual(NoteDocument.parseInlines("a **b** *c* `d`"), [text("a "), .bold("b"), text(" "), .italic("c"), text(" "), .code("d")])
    }

    func testLinkWithLabelAndTarget() {
        XCTAssertEqual(NoteDocument.parseInlines("see [Second](second.md) now"),
                       [text("see "), .link(label: "Second", target: "second.md"), text(" now")])
    }

    func testImageLine() {
        XCTAssertEqual(NoteDocument.parse("![00:12](<x-frames/a.jpg>)"), [.image(alt: "00:12", target: "x-frames/a.jpg")])
        XCTAssertEqual(NoteDocument.parse("![a](b.jpg)"), [.image(alt: "a", target: "b.jpg")])
    }

    func testUnbalancedMarkupStaysText() {
        XCTAssertEqual(NoteDocument.parseInlines("a **b and `c [d](e"), [text("a **b and `c [d](e")])
        XCTAssertEqual(NoteDocument.parseInlines("****"), [text("****")])
    }

    func testBackslashEscapesDrawAsPlainText() {
        // What magpie/mdsafe.py writes for outside text: no link, no backslash on screen.
        XCTAssertEqual(NoteDocument.parseInlines(#"see \[x\](http://t.example/p.gif) and Array\<String\>"#),
                       [text("see [x](http://t.example/p.gif) and Array<String>")])
        XCTAssertEqual(NoteDocument.parseInlines(#"\`\`\`swift and \*not italic\*"#), [text("```swift and *not italic*")])
        XCTAssertEqual(NoteDocument.parse(#"- **[00:03]** \[Music\] plays"#),
                       [.bullet(inlines: [.bold("[00:03]"), text(" [Music] plays")])])
        XCTAssertEqual(NoteDocument.parse(#"# A \<b\> title"#), [.heading(level: 1, inlines: [text("A <b> title")])])
        // An escaped label inside Magpie's own link keeps the link and drops the backslashes.
        XCTAssertEqual(NoteDocument.parseInlines(#"[C\[++\]](../topics/c.md)"#),
                       [.link(label: "C[++]", target: "../topics/c.md")])
        // A backslash before a letter, and a lone trailing one, stay as written.
        XCTAssertEqual(NoteDocument.parseInlines(#"C:\path \"#), [text(#"C:\path \"#)])
        // Inside a code span the text stays as written.
        XCTAssertEqual(NoteDocument.parseInlines(#"`a\[b`"#), [.code(#"a\[b"#)])
    }

    func testEmptyFile() {
        XCTAssertEqual(NoteDocument.parse(""), [])
        XCTAssertEqual(NoteDocument.parse("---\n---\n"), [])
    }

    func testHashWithoutSpaceIsAParagraph() {
        XCTAssertEqual(NoteDocument.parse("#hashtag"), [.paragraph(inlines: [text("#hashtag")])])
    }

    func testFrontMatterFields() {
        let fm = NoteDocument.frontMatter("---\nsource: \"https://x.y/z\"\nkind: article\n---\nbody")
        XCTAssertEqual(fm["source"], "https://x.y/z")
        XCTAssertEqual(fm["kind"], "article")
        XCTAssertEqual(NoteDocument.frontMatter("no front matter"), [:])
    }

    func testArticleFixture() throws {
        let raw = String(decoding: Fixture.data("note-article.md"), as: UTF8.self)
        let blocks = NoteDocument.parse(raw)
        XCTAssertEqual(blocks, [
            .heading(level: 1, inlines: [text("Agents at work")]),
            .paragraph(inlines: [.bold("Topics:"), text(" "), .link(label: "Agents", target: "../topics/agents.md")]),
            .paragraph(inlines: [text("Topics: "), .link(label: "Agents", target: "../topics/agents.md")]),
            .heading(level: 2, inlines: [text("Summary")]),
            .paragraph(inlines: [text("Agents plan and "), .italic("act"), text(". See "), .link(label: "Second", target: "second.md"), text(".")]),
            .heading(level: 2, inlines: [text("Key points")]),
            .bullet(inlines: [text("First point with "), .code("code")]),
            .bullet(inlines: [text("Second "), .bold("bold"), text(" point")]),
        ])
    }

    func testVideoFixture() throws {
        let raw = String(decoding: Fixture.data("note-video.md"), as: UTF8.self)
        XCTAssertEqual(NoteDocument.parse(raw), [
            .heading(level: 1, inlines: [text("A talk")]),
            .heading(level: 2, inlines: [text("What the video shows")]),
            .image(alt: "00:12", target: "second-frames/x.jpg"),
            .paragraph(inlines: [text("A frame about "), .link(label: "the baseline", target: "../baseline.md"), text(".")]),
        ])
    }

    func testOneMegabyteParsesFast() {
        let line = "Some **bold** words with [a link](a.md) and `code` and stray * marks ** here\n"
        let big = String(repeating: line, count: 1_000_000 / line.count)
        let start = Date()
        XCTAssertFalse(NoteDocument.parse(big).isEmpty)
        let hostile = String(repeating: "*", count: 500_000) + String(repeating: "[", count: 250_000)
        _ = NoteDocument.parse(hostile)
        XCTAssertLessThan(Date().timeIntervalSince(start), 1.5)
    }
}
