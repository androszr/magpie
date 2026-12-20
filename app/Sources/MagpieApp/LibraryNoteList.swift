import MagpieCore
import SwiftUI

struct LibraryNoteList: View {
    @ObservedObject var library: LibraryStore
    @FocusState private var searchFocused: Bool

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search notes", text: $library.query)
                    .textFieldStyle(.plain)
                    .focused($searchFocused)
                if !library.query.isEmpty {
                    Button { library.query = "" } label: { Image(systemName: "xmark.circle.fill") }
                        .buttonStyle(.plain).foregroundStyle(.secondary)
                }
            }
            .padding(8)
            Divider()
            if let note = library.simpleSearchNote {
                Text(note).font(.caption).foregroundStyle(.secondary).padding(.vertical, 4)
            }
            content
        }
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
            VStack { Spacer(); ProgressView(); Spacer() }.frame(maxWidth: .infinity)
        case .noKnowledgeBase:
            message(LibraryText.noKnowledgeBase)
        case .empty:
            message(LibraryText.noMatches)
        case .failed(let text):
            message(text)
        default:
            List(selection: Binding(get: { library.selectedPath }, set: { path in
                if let row = library.rows.first(where: { $0.path == path }) { library.select(row) }
            })) {
                ForEach(library.rows) { row in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(highlighted(row.displayTitle, terms: library.highlightTerms)).font(.headline).lineLimit(2)
                        if !row.summary.isEmpty { Text(highlighted(row.summary, terms: library.highlightTerms)).font(.subheadline).foregroundStyle(.secondary).lineLimit(2) }
                        Text([row.ingested, row.kind].filter { !$0.isEmpty }.joined(separator: "  "))
                            .font(.caption).foregroundStyle(.tertiary)
                    }
                    .padding(.vertical, 2)
                    .tag(row.path)
                }
                if library.canLoadMore {
                    HStack {
                        Text("Showing \(library.rows.count) of \(library.total)").font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        if library.loadingMore {
                            ProgressView().controlSize(.small)
                        } else {
                            Button("Show more") { library.loadMore() }.controlSize(.small)
                        }
                    }
                    .onAppear { library.loadMore() }
                }
            }
        }
    }

    private func message(_ text: String) -> some View {
        VStack { Spacer(); Text(text).foregroundStyle(.secondary).multilineTextAlignment(.center).padding(); Spacer() }
            .frame(maxWidth: .infinity)
    }
}
