import Foundation

/// The order of the note list. The raw value is what `magpie list --sort` takes and what is saved.
public enum LibrarySort: String, CaseIterable, Equatable {
    case newest, oldest, longest, title

    public var label: String {
        switch self {
        case .newest: return "Newest first"
        case .oldest: return "Oldest first"
        case .longest: return "Longest first"
        case .title: return "Title A to Z"
        }
    }

    /// Unknown or missing (a newer build's sort, a damaged value) reads as newest.
    public static func decode(_ raw: String?) -> LibrarySort {
        raw.flatMap { LibrarySort(rawValue: $0) } ?? .newest
    }
}
