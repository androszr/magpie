import MagpieCore
import SwiftUI

struct LibraryNoteList: View {
    @ObservedObject var library: LibraryStore

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search notes", text: $library.query)
                    .textFieldStyle(.plain)
                if !library.query.isEmpty {
                    Button { library.query = "" } label: { Image(systemName: "xmark.circle.fill") }
                        .buttonStyle(.plain).foregroundStyle(.secondary)
                }
            }
            .padding(8)
            Divider()
            HStack {
                Picker("Sort", selection: Binding(get: { library.sort }, set: { library.setSort($0) })) {
                    ForEach(LibrarySort.allCases, id: \.self) { Text($0.label).tag($0) }
                }
                .pickerStyle(.menu)
                .fixedSize()
                .disabled(!library.sortApplies)
                if !library.sortApplies {
                    Text("Best match first while searching").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
            }
            .padding(.horizontal, 8).padding(.vertical, 4)
            Divider()
            if let note = library.simpleSearchNote {
                Text(note).font(.caption).foregroundStyle(.secondary).padding(.vertical, 4)
            }
            content
        }
        .navigationTitle("Notes")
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
                    HStack(alignment: .top, spacing: 8) {
                        Image(systemName: row.symbolName)
                            .foregroundStyle(.secondary)
                            .frame(width: 18)
                            .accessibilityLabel(row.kindLabel)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.displayTitle).font(.headline).lineLimit(2)
                            Text(row.subtitle).font(.subheadline)
                                .foregroundStyle(row.hasSummary ? .secondary : .tertiary)
                                .italic(!row.hasSummary).lineLimit(2)
                            if !row.detailLine.isEmpty {
                                Text(row.detailLine).font(.caption).foregroundStyle(.tertiary).lineLimit(1)
                            }
                        }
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
