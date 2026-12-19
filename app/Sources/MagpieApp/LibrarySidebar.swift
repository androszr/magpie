import MagpieCore
import SwiftUI

struct LibrarySidebar: View {
    @ObservedObject var library: LibraryStore

    private let sections: [(facet: String, title: String)] = [
        ("topic", "Topic"), ("kind", "Kind"), ("vendor", "Vendor"), ("model", "Model"),
        ("tool", "Tool"), ("tag", "Tag"), ("baseline", "Where we are today"),
    ]

    var body: some View {
        List {
            if !library.filters.isEmpty {
                Button("Clear filters") { library.clearFilters() }
            }
            ForEach(sections, id: \.facet) { section in
                let items = library.facets.facets(for: section.facet)
                if !items.isEmpty {
                    Section(section.title) {
                        ForEach(items) { item in
                            let on = library.filters[section.facet] == item.value
                            Button {
                                library.setFilter(section.facet, on ? nil : item.value)
                            } label: {
                                HStack {
                                    Image(systemName: on ? "checkmark.square.fill" : "square")
                                        .foregroundStyle(on ? Color.accentColor : .secondary)
                                    Text(item.label).lineLimit(1)
                                    Spacer()
                                    Text("\(item.count)").foregroundStyle(.secondary).monospacedDigit()
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .navigationTitle("Library")
    }
}
