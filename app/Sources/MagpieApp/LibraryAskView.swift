import MagpieCore
import SwiftUI

struct LibraryAskView: View {
    @ObservedObject var library: LibraryStore
    @State private var confirmingClearAll = false
    @State private var hoveredID: UUID?

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            mainColumn
            Divider()
            historyColumn
        }
    }

    private var mainColumn: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                TextField("Ask a question about your notes", text: $library.question)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { library.ask() }
                    .disabled(library.isAsking)
                if library.canClear {
                    Button { library.clearQuestion() } label: { Image(systemName: "xmark.circle.fill") }
                        .buttonStyle(.borderless)
                        .help("Clear the question and the answer")
                        .accessibilityLabel("Clear the question and the answer")
                }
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
            if library.showingSavedAnswer, let id = library.shownPastAskID,
               let entry = library.pastAsks.first(where: { $0.id == id }) {
                HStack {
                    Text("Saved answer from \(entry.askedAt.formatted(.relative(presentation: .named)))")
                        .foregroundStyle(.secondary)
                    Button("Ask again") { library.askAgain(id) }.disabled(!entry.canAskAgain || library.isAsking)
                }
            }
            ScrollView { answer.frame(maxWidth: .infinity, alignment: .leading) }
        }
        .padding(20)
    }

    private var historyColumn: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("History").font(.headline)
            if library.pastAsks.isEmpty {
                Text("Questions you ask are kept here.").foregroundStyle(.secondary).font(.callout)
                Spacer()
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 2) {
                        ForEach(library.pastAsks) { entry in historyRow(entry) }
                    }
                }
            }
            Button("Clear all") { confirmingClearAll = true }
                .disabled(library.pastAsks.isEmpty || library.isAsking)
                .confirmationDialog("Clear the whole history?", isPresented: $confirmingClearAll) {
                    Button("Clear all", role: .destructive) { library.clearPastAsks() }
                    Button("Cancel", role: .cancel) {}
                }
        }
        .padding(12)
        .frame(width: 260)
    }

    private func historyRow(_ entry: AskHistoryEntry) -> some View {
        HStack(spacing: 4) {
            VStack(alignment: .leading, spacing: 2) {
                Text(entry.title).lineLimit(1).truncationMode(.tail)
                Text(entry.askedAt, style: .relative).font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if hoveredID == entry.id {
                Menu {
                    Button("Ask again") { library.askAgain(entry.id) }.disabled(!entry.canAskAgain)
                    Button("Delete", role: .destructive) { library.removePastAsk(entry.id) }
                } label: { Image(systemName: "ellipsis.circle") }
                    .menuStyle(.borderlessButton).fixedSize()
            }
        }
        .padding(6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(entry.id == library.shownPastAskID ? Color.accentColor.opacity(0.18) : Color.clear,
                    in: RoundedRectangle(cornerRadius: 6))
        .contentShape(Rectangle())
        .onTapGesture { library.showPastAsk(entry.id) }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(entry.title)
        .accessibilityAction { library.showPastAsk(entry.id) }
        .accessibilityAction(named: "Ask again") { if entry.canAskAgain { library.askAgain(entry.id) } }
        .accessibilityAction(named: "Delete") { library.removePastAsk(entry.id) }
        .onHover { hoveredID = $0 ? entry.id : (hoveredID == entry.id ? nil : hoveredID) }
        .contextMenu {
            Button("Ask again") { library.askAgain(entry.id) }.disabled(!entry.canAskAgain)
            Button("Delete", role: .destructive) { library.removePastAsk(entry.id) }
        }
        .disabled(library.isAsking)
    }

    private var digestMenu: some View {
        Menu("Digest") {
            if let topic = library.filters.topic {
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
