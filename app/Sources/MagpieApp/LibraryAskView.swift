import MagpieCore
import SwiftUI

struct LibraryAskView: View {
    @ObservedObject var library: LibraryStore

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                TextField("Ask a question about your notes", text: $library.question)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { library.ask() }
                    .disabled(library.isAsking)
                if library.isAsking {
                    Button("Stop") { library.stopAsking() }
                } else {
                    Button("Ask") { library.ask() }
                        .disabled(library.question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                digestMenu
            }
            Toggle("Keep the answer in the knowledge base", isOn: $library.saveAnswer)
                .toggleStyle(.checkbox)
                .disabled(library.isAsking)
            Divider()
            ScrollView { answer.frame(maxWidth: .infinity, alignment: .leading) }
        }
        .padding(20)
    }

    private var digestMenu: some View {
        Menu("Digest") {
            if library.filters.topic.count == 1, let topic = library.filters.topic.first {
                Button("By the selected topic (\(topic))") { library.digest(.topic(topic)) }
            }
            Button("Since the start of this month") { library.digest(.thisMonth) }
            Button("Against where we are today") { library.digest(.baseline) }
            Button("Disagreements") { library.digest(.disagreements) }
        }
        .fixedSize()
        .disabled(library.isAsking)
    }

    @ViewBuilder private var answer: some View {
        switch library.askState {
        case .idle:
            Text("Type a question and press Return. The answer rests only on your notes.").foregroundStyle(.secondary)
        case .asking(let started):
            TimelineView(.periodic(from: started, by: 1)) { context in
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("Reading your notes\u{2026} \(Int(context.date.timeIntervalSince(started))) s").foregroundStyle(.secondary)
                }
            }
        case .failed(let text):
            Text(text).foregroundStyle(.secondary)
        case .answered(let a):
            VStack(alignment: .leading, spacing: 12) {
                ForEach(Array(a.paragraphs.enumerated()), id: \.offset) { _, p in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(p.text).textSelection(.enabled)
                        HStack(spacing: 4) {
                            ForEach(p.sources, id: \.self) { n in
                                if let source = a.source(n) {
                                    Button("\(n)") { library.openCitation(source) }
                                        .help(source.title)
                                        .buttonStyle(.bordered).controlSize(.small)
                                }
                            }
                        }
                    }
                }
                if !a.notCovered.isEmpty {
                    Text("Not covered by the notes").font(.headline)
                    ForEach(a.notCovered, id: \.self) { Text("\u{2022} \($0)") }
                }
                if !a.uncited.isEmpty {
                    Text("Said without a source").font(.headline)
                    ForEach(a.uncited, id: \.self) { Text("\u{2022} \($0)") }
                }
                if !a.sources.isEmpty {
                    Text("Sources").font(.headline)
                    ForEach(a.sources) { s in
                        Button("\(s.n). \(s.title.isEmpty ? s.label : s.title)") { library.openCitation(s) }.buttonStyle(.link)
                    }
                }
                if a.savedPath != nil { Label("Saved to the knowledge base", systemImage: "checkmark.circle").foregroundStyle(.secondary) }
            }
        }
    }
}
