import MagpieCore
import SwiftUI

struct LibraryNoteList: View {
    @ObservedObject var library: LibraryStore
    @FocusState private var searchFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: Signal.Space.sm) {
                Image(systemName: "magnifyingglass").foregroundStyle(Signal.subtle)
                TextField("Search notes", text: $library.query)
                    .textFieldStyle(.plain)
                    .font(Signal.prose(13))
                    .foregroundStyle(Signal.text)
                    .focused($searchFocused)
                if !library.query.isEmpty {
                    Button { library.query = "" } label: { Image(systemName: "xmark.circle.fill") }
                        .buttonStyle(.plain).foregroundStyle(Signal.subtle)
                }
            }
            .padding(.horizontal, Signal.Space.sm)
            .padding(.vertical, 6)
            .background(RoundedRectangle(cornerRadius: Signal.controlRadius).fill(Signal.well))
            .overlay(RoundedRectangle(cornerRadius: Signal.controlRadius)
                .strokeBorder(searchFocused ? Signal.accent : Signal.line, lineWidth: 1))
            .padding(Signal.Space.sm)
            Rectangle().fill(Signal.line).frame(height: 1)
            HStack(spacing: Signal.Space.sm) {
                Picker("Sort", selection: Binding(get: { library.sort }, set: { library.setSort($0) })) {
                    ForEach(LibrarySort.allCases, id: \.self) { Text($0.label).tag($0) }
                }
                .pickerStyle(.menu)
                .fixedSize()
                .disabled(!library.sortApplies)
                if !library.sortApplies {
                    Text("Best match first while searching").font(Signal.prose(11)).foregroundStyle(Signal.muted)
                }
                Spacer()
            }
            .padding(.horizontal, Signal.Space.sm).padding(.vertical, 4)
            Rectangle().fill(Signal.line).frame(height: 1)
            if let note = library.simpleSearchNote {
                Text(note).font(Signal.prose(11)).foregroundStyle(Signal.muted).padding(.vertical, 4)
            }
            content
        }
        .background(Signal.canvas)
        .navigationTitle("Notes")
        .onChange(of: library.searchFocusRequested) { _, _ in takeFocusIfRequested() }
        .onAppear { takeFocusIfRequested() }
    }

    private func takeFocusIfRequested() {
        guard library.searchFocusRequested else { return }
        searchFocused = true
        library.searchFocusHandled()
    }

    @ViewBuilder private var content: some View {
        switch library.listState {
        case .idle where library.rows.isEmpty, .loading where library.rows.isEmpty:
            VStack { Spacer(); ProgressView().controlSize(.small); Spacer() }.frame(maxWidth: .infinity)
        case .noKnowledgeBase:
            message(LibraryText.noKnowledgeBase)
        case .empty:
            message(LibraryText.noMatches)
        case .failed(let text):
            message(text)
        default:
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(spacing: 2) {
                        ForEach(library.rows) { row in
                            rowButton(row).id(row.path)
                        }
                        if library.canLoadMore {
                            HStack {
                                Text("Showing \(library.rows.count) of \(library.total)")
                                    .font(Signal.prose(11)).foregroundStyle(Signal.muted)
                                Spacer()
                                if library.loadingMore {
                                    ProgressView().controlSize(.small)
                                } else {
                                    Button("Show more") { library.loadMore() }
                                        .buttonStyle(SignalButton(variant: .quiet, size: 11))
                                }
                            }
                            .padding(Signal.Space.sm)
                            .onAppear { library.loadMore() }
                        }
                    }
                    .padding(Signal.Space.xs)
                }
                .focusable()
                .focusEffectDisabled()
                .onKeyPress(.downArrow) { library.selectAdjacent(1); return .handled }
                .onKeyPress(.upArrow) { library.selectAdjacent(-1); return .handled }
                .onChange(of: library.selectedPath) { _, path in
                    if let path { withAnimation(.easeOut(duration: 0.12)) { proxy.scrollTo(path) } }
                }
            }
        }
    }

    private func rowButton(_ row: NoteRow) -> some View {
        let selected = row.path == library.selectedPath
        return Button { library.select(row) } label: {
            HStack(alignment: .top, spacing: 0) {
                Rectangle().fill(selected ? Signal.accent : Color.clear).frame(width: 2)
                Image(systemName: row.symbolName)
                    .foregroundStyle(Signal.subtle)
                    .frame(width: 18)
                    .padding(.leading, Signal.Space.sm)
                    .padding(.top, 7)
                    .accessibilityLabel(row.kindLabel)
                VStack(alignment: .leading, spacing: 2) {
                    Text(highlighted(row.displayTitle, terms: library.highlightTerms)).font(Signal.prose(13, weight: .semibold)).foregroundStyle(Signal.text).lineLimit(2)
                    if row.hasSummary {
                        Text(highlighted(row.summary, terms: library.highlightTerms)).font(Signal.prose(12)).foregroundStyle(Signal.muted).lineLimit(2)
                    } else {
                        Text(row.subtitle).font(Signal.prose(12)).italic().foregroundStyle(Signal.subtle).lineLimit(1)
                    }
                    if !row.detailLine.isEmpty {
                        Text(row.detailLine).font(Signal.mono(10)).foregroundStyle(Signal.subtle).lineLimit(1)
                    }
                }
                .padding(.horizontal, Signal.Space.sm)
                .padding(.vertical, 6)
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Signal.controlRadius).fill(selected ? Signal.raised : Color.clear))
            .clipShape(RoundedRectangle(cornerRadius: Signal.controlRadius))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .modifier(HoverUnlessSelected(selected: selected))
    }

    private func message(_ text: String) -> some View {
        VStack {
            Spacer()
            Text(text).font(Signal.prose(12)).foregroundStyle(Signal.muted).multilineTextAlignment(.center).padding()
            Spacer()
        }
        .frame(maxWidth: .infinity)
    }
}

private struct HoverUnlessSelected: ViewModifier {
    let selected: Bool
    func body(content: Content) -> some View {
        if selected { content } else { content.quietHover() }
    }
}
