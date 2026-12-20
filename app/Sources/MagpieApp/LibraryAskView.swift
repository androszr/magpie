import MagpieCore
import SwiftUI

struct LibraryAskView: View {
    @ObservedObject var library: LibraryStore
    @FocusState private var asking: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                TextField("Ask a question about your notes", text: $library.question)
                    .textFieldStyle(.plain)
                    .font(Signal.prose(13))
                    .foregroundStyle(Signal.text)
                    .focused($asking)
                    .padding(.horizontal, Signal.Space.sm)
                    .padding(.vertical, 6)
                    .background(RoundedRectangle(cornerRadius: Signal.controlRadius).fill(Signal.well))
                    .overlay(RoundedRectangle(cornerRadius: Signal.controlRadius)
                        .strokeBorder(asking ? Signal.accent : Signal.line, lineWidth: 1))
                    .onSubmit { library.ask() }
                    .disabled(library.isAsking)
                if library.isAsking {
                    Button("Stop") { library.stopAsking() }
                        .buttonStyle(SignalButton(variant: .danger, size: 12))
                } else {
                    Button("Ask") { library.ask() }
                        .buttonStyle(SignalButton(variant: .primary, size: 12))
                        .disabled(library.question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                digestMenu
            }
            Toggle(isOn: $library.saveAnswer) {
                Text("Keep the answer in the knowledge base").font(Signal.prose(12)).foregroundStyle(Signal.text)
            }
            .toggleStyle(.checkbox)
            .disabled(library.isAsking)
            Rectangle().fill(Signal.line).frame(height: 1)
            ScrollView { answer.frame(maxWidth: .infinity, alignment: .leading) }
        }
        .padding(20)
        .background(Signal.canvas)
    }

    private var digestMenu: some View {
        Menu {
            if library.filters.topic.count == 1, let topic = library.filters.topic.first {
                Button("By the selected topic (\(topic))") { library.digest(.topic(topic)) }
            }
            Button("Since the start of this month") { library.digest(.thisMonth) }
            Button("Against where we are today") { library.digest(.baseline) }
            Button("Disagreements") { library.digest(.disagreements) }
        } label: {
            Text("Digest").font(Signal.prose(12, weight: .semibold)).foregroundStyle(Signal.text)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .disabled(library.isAsking)
    }

    private func body13(_ text: String) -> some View {
        Text(text).font(Signal.prose(13)).foregroundStyle(Signal.muted)
    }

    private func title(_ text: String) -> some View {
        Text(text).font(Signal.prose(14, weight: .semibold)).foregroundStyle(Signal.text)
    }

    @ViewBuilder private var answer: some View {
        switch library.askState {
        case .idle:
            body13("Type a question and press Return. The answer rests only on your notes.")
        case .asking(let started):
            TimelineView(.periodic(from: started, by: 1)) { context in
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    body13("Reading your notes\u{2026} \(Int(context.date.timeIntervalSince(started))) s")
                }
            }
        case .failed(let text):
            body13(text)
        case .answered(let a):
            VStack(alignment: .leading, spacing: 12) {
                ForEach(Array(a.paragraphs.enumerated()), id: \.offset) { _, p in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(p.text).font(Signal.prose(14)).foregroundStyle(Signal.text).textSelection(.enabled)
                        HStack(spacing: 4) {
                            ForEach(p.sources, id: \.self) { n in
                                if let source = a.source(n) {
                                    Button("\(n)") { library.openCitation(source) }
                                        .help(source.title)
                                        .buttonStyle(SignalButton(variant: .secondary, size: 11))
                                }
                            }
                        }
                    }
                }
                if !a.notCovered.isEmpty {
                    title("Not covered by the notes")
                    ForEach(a.notCovered, id: \.self) {
                        Text("\u{2022} \($0)").font(Signal.prose(14)).foregroundStyle(Signal.text)
                    }
                }
                if !a.uncited.isEmpty {
                    title("Said without a source")
                    ForEach(a.uncited, id: \.self) {
                        Text("\u{2022} \($0)").font(Signal.prose(14)).foregroundStyle(Signal.text)
                    }
                }
                if !a.sources.isEmpty {
                    title("Sources")
                    ForEach(a.sources) { s in
                        Button("\(s.n). \(s.title.isEmpty ? s.label : s.title)") { library.openCitation(s) }
                            .buttonStyle(SignalButton(variant: .quiet, size: 12))
                    }
                }
                if a.savedPath != nil {
                    Label { body13("Saved to the knowledge base") } icon: {
                        Image(systemName: "checkmark.circle").foregroundStyle(Signal.accent)
                    }
                }
            }
        }
    }
}
