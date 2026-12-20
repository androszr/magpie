import XCTest
@testable import MagpieCore

final class KnowledgeBasesTests: XCTestCase {
    func testFullAnswerDecodes() {
        let list = KnowledgeBaseList.decode(Fixture.data("kb-list.json"))
        XCTAssertEqual(list.current, "cooking")
        XCTAssertEqual(list.bases.map(\.id), ["ai-corporate", "cooking"])
        XCTAssertEqual(list.currentBase.name, "Cooking")
        XCTAssertEqual(list.currentBase.about, "Cooking at home")
        XCTAssertEqual(list.currentBase.topics.map(\.slug), ["recipes", "techniques"])
        XCTAssertFalse(list.currentBase.exists)
        XCTAssertTrue(list.bases[0].builtin)
        XCTAssertEqual(list.name(for: "ai-corporate"), "AI Corporate")
        XCTAssertNil(list.name(for: "gone"))
        XCTAssertEqual(list.name(for: nil), "AI Corporate", "a job from before knowledge bases went into AI Corporate")
    }

    func testSparseAnswerKeepsWhatItCanAndDefaultsTheRest() {
        let list = KnowledgeBaseList.decode(Fixture.data("kb-list-sparse.json"))
        XCTAssertEqual(list.bases.map(\.id), ["ai-corporate", "garden"])
        XCTAssertEqual(list.current, "ai-corporate", "no current key: AI Corporate")
        XCTAssertTrue(list.bases[0].builtin, "the built-in id is built in even without the flag")
        XCTAssertFalse(list.bases[1].builtin)
        XCTAssertEqual(list.bases[1].topics.map(\.slug), ["beds"])
        XCTAssertEqual(list.bases[1].topics[0].name, "beds")
        XCTAssertEqual(list.bases[1].about, "")
    }

    func testBrokenAnswerIsAICorporateAtTheSettingsFolder() {
        for data in [Data("{not json".utf8), Data("[1,2]".utf8), Data("{\"bases\": []}".utf8), Data()] {
            let list = KnowledgeBaseList.decode(data, kbDir: "/kb")
            XCTAssertEqual(list, KnowledgeBaseList.fallback(kbDir: "/kb"))
            XCTAssertEqual(list.currentBase.id, "ai-corporate")
            XCTAssertEqual(list.currentBase.name, "AI Corporate")
            XCTAssertEqual(list.currentBase.path, "/kb")
        }
    }

    func testUnknownCurrentFallsBackToTheBuiltInBase() {
        let json = #"{"current": "gone", "bases": [{"id": "garden", "name": "Garden", "path": "/g"}, {"id": "ai-corporate", "name": "Work", "path": "/kb", "builtin": true}]}"#
        let list = KnowledgeBaseList.decode(Data(json.utf8))
        XCTAssertEqual(list.current, "ai-corporate")
        XCTAssertEqual(list.currentBase.name, "Work")
    }

    func testUnknownKeysAreIgnoredAndDuplicateIdsKeepTheFirst() {
        let json = #"{"current": "a", "extra": true, "bases": [{"id": "a", "name": "A", "path": "/a", "new": 1}, {"id": "a", "name": "B", "path": "/b"}]}"#
        let list = KnowledgeBaseList.decode(Data(json.utf8))
        XCTAssertEqual(list.bases.count, 1)
        XCTAssertEqual(list.bases[0].name, "A")
    }

    func testOnlyARealAnswerCountsAsLoaded() {
        XCTAssertTrue(KnowledgeBaseList.decode(Fixture.data("kb-list.json")).loaded)
        XCTAssertFalse(KnowledgeBaseList.decode(Data("{}".utf8)).loaded)
        XCTAssertFalse(KnowledgeBaseList.fallback().loaded)
    }

    func testClearingEveryTopicSendsGeneral() {
        XCTAssertEqual(KnowledgeBaseArguments.editTopics([]), ["General"])
        XCTAssertEqual(KnowledgeBaseArguments.editTopics(["A"]), ["A"])
        XCTAssertEqual(KnowledgeBaseArguments.edit(id: "c", about: nil, topics: KnowledgeBaseArguments.editTopics([]), path: nil),
                       ["kb", "edit", "--json", "--topic=General", "--", "c"])
    }

    func testCommandArgumentsKeepTypedTextOutOfOptions() {
        XCTAssertEqual(KnowledgeBaseArguments.list, ["kb", "list", "--json"])
        XCTAssertEqual(KnowledgeBaseArguments.use(id: "cooking"), ["kb", "use", "--json", "--", "cooking"])
        XCTAssertEqual(KnowledgeBaseArguments.add(name: "-odd", path: nil, about: "-x", topics: ["A", "-B"]),
                       ["kb", "add", "--json", "--about=-x", "--topic=A", "--topic=-B", "--", "-odd"])
        XCTAssertEqual(KnowledgeBaseArguments.add(name: "C", path: "/p", about: "", topics: []),
                       ["kb", "add", "--json", "--path=/p", "--", "C"])
        XCTAssertEqual(KnowledgeBaseArguments.rename(id: "c", name: "-New"), ["kb", "rename", "--json", "--", "c", "-New"])
        XCTAssertEqual(KnowledgeBaseArguments.edit(id: "c", about: "", topics: ["T"], path: nil),
                       ["kb", "edit", "--json", "--about=", "--topic=T", "--", "c"])
        XCTAssertEqual(KnowledgeBaseArguments.remove(id: "c"), ["kb", "remove", "--json", "--", "c"])
        XCTAssertEqual(KnowledgeBaseArguments.topicLines(" Recipes \n\n Techniques\n"), ["Recipes", "Techniques"])
    }

    func testLoadBasesThroughTheCommand() {
        let ok = PipelineCommand { args, _ in
            XCTAssertEqual(args.prefix(2), ["kb", args[1]])
            return CommandOutput(status: 0, stdout: String(decoding: Fixture.data("kb-list.json"), as: UTF8.self), stderr: "")
        }
        XCTAssertEqual(ok.loadBases().current, "cooking")
        let failed = PipelineCommand { _, _ in CommandOutput(status: 1, stdout: "", stderr: "boom") }
        XCTAssertEqual(failed.loadBases(kbDir: "/kb"), .fallback(kbDir: "/kb"))
        let refused = PipelineCommand { _, _ in
            CommandOutput(status: 2, stdout: "", stderr: "error: another knowledge base is already called Cooking (name_taken)\n")
        }
        XCTAssertEqual(refused.addBase(name: "Cooking", path: nil, about: "", topics: []),
                       "another knowledge base is already called Cooking (name_taken)")
        XCTAssertNil(ok.useBase(id: "cooking"))
    }
}
