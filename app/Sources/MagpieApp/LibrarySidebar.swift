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
                    let expanded = library.expandedFacets.contains(section.facet)
                    let slice = FacetVisibility.slice(items, selected: library.filters[section.facet], expanded: expanded)
                    Section(section.title) {
                        ForEach(slice.shown) { item in
                            let on = library.filters.contains(section.facet, item.value)
                            Button {
                                library.toggleFilter(section.facet, item.value)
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
                        if slice.hiddenCount > 0 {
                            Button("Show \(slice.hiddenCount) more") {
                                library.toggleExpanded(section.facet, hiddenCount: slice.hiddenCount)
                            }
                            .buttonStyle(.link)
                        } else if expanded && items.count > FacetVisibility.defaultLimit {
                            Button("Show fewer") { library.toggleExpanded(section.facet) }
                                .buttonStyle(.link)
                        }
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .navigationTitle("Library")
    }
}
