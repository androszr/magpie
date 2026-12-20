import Foundation

public struct FacetSlice: Equatable {
    public var shown: [Facet]
    public var hiddenCount: Int
}

/// Which values of one filter section the side column draws.
public enum FacetVisibility {
    public static let defaultLimit = 8

    /// Most common first (ties by label, then value). Collapsed: the first `limit`, plus any ticked value
    /// beyond them, plus any ticked value no longer in `items` (so a stale tick can still be cleared).
    public static func slice(_ items: [Facet], selected: [String], expanded: Bool, limit: Int = defaultLimit) -> FacetSlice {
        let ordered = items.sorted { a, b in
            if a.count != b.count { return a.count > b.count }
            let order = a.label.localizedCaseInsensitiveCompare(b.label)
            if order != .orderedSame { return order == .orderedAscending }
            return a.value < b.value
        }
        let known = Set(ordered.map { $0.value })
        let missing = selected.filter { !known.contains($0) }.map { Facet(value: $0, label: $0, count: 0) }
        if expanded { return FacetSlice(shown: ordered + missing, hiddenCount: 0) }
        var shown: [Facet] = []
        for (i, f) in ordered.enumerated() where i < limit || selected.contains(f.value) { shown.append(f) }
        return FacetSlice(shown: shown + missing, hiddenCount: ordered.count - shown.count)
    }
}
