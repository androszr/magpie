import MagpieCore
import SwiftUI

struct LibrarySidebar: View {
    @ObservedObject var library: LibraryStore

    private let sections: [(facet: String, title: String)] = [
        ("topic", "Topic"), ("kind", "Kind"), ("vendor", "Vendor"), ("model", "Model"),
        ("tool", "Tool"), ("tag", "Tag"), ("baseline", "Where we are today"),
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Signal.Space.md) {
                if !library.filters.isEmpty {
                    Button("Clear filters") { library.clearFilters() }
                        .buttonStyle(SignalButton(variant: .quiet, size: 11))
                }
                ForEach(sections, id: \.facet) { section in
                    let items = library.facets.facets(for: section.facet)
                    if !items.isEmpty {
                        let expanded = library.expandedFacets.contains(section.facet)
                        let slice = FacetVisibility.slice(items, selected: library.filters[section.facet], expanded: expanded)
                        VStack(alignment: .leading, spacing: 2) {
                            LibrarySectionTitle(text: section.title)
                                .padding(.horizontal, Signal.Space.sm)
                                .padding(.bottom, 2)
                            ForEach(slice.shown) { item in
                                let on = library.filters.contains(section.facet, item.value)
                                Button {
                                    library.toggleFilter(section.facet, item.value)
                                } label: {
                                    HStack(spacing: Signal.Space.sm) {
                                        Image(systemName: on ? "checkmark.square.fill" : "square")
                                            .foregroundStyle(on ? Signal.accent : Signal.subtle)
                                        Text(item.label).font(Signal.prose(12)).foregroundStyle(Signal.text).lineLimit(1)
                                        Spacer()
                                        Text("\(item.count)").font(Signal.mono(11)).foregroundStyle(Signal.subtle)
                                    }
                                    .padding(.horizontal, Signal.Space.sm)
                                    .padding(.vertical, 4)
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .quietHover()
                            }
                            if slice.hiddenCount > 0 {
                                Button("Show \(slice.hiddenCount) more") {
                                    library.toggleExpanded(section.facet, hiddenCount: slice.hiddenCount)
                                }
                                .buttonStyle(SignalButton(variant: .quiet, size: 11))
                                .padding(.horizontal, Signal.Space.sm)
                            } else if expanded && items.count > FacetVisibility.defaultLimit {
                                Button("Show fewer") { library.toggleExpanded(section.facet) }
                                    .buttonStyle(SignalButton(variant: .quiet, size: 11))
                                    .padding(.horizontal, Signal.Space.sm)
                            }
                        }
                    }
                }
            }
            .padding(Signal.Space.sm)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Signal.surface)
        .navigationTitle("Library")
    }
}
