import Foundation

/// The ways to narrow the list: any number of values per facet (any one matches);
/// every facet that has values must match.
public struct LibraryFilters: Equatable, Codable {
    public var topic: [String]
    public var kind: [String]
    public var vendor: [String]
    public var model: [String]
    public var tool: [String]
    public var tag: [String]
    public var baseline: [String]

    public init(topic: [String] = [], kind: [String] = [], vendor: [String] = [], model: [String] = [],
                tool: [String] = [], tag: [String] = [], baseline: [String] = []) {
        self.topic = Self.clean(topic); self.kind = Self.clean(kind); self.vendor = Self.clean(vendor)
        self.model = Self.clean(model); self.tool = Self.clean(tool); self.tag = Self.clean(tag)
        self.baseline = Self.clean(baseline)
    }

    public static let facetNames = ["topic", "kind", "vendor", "model", "tool", "tag", "baseline"]

    /// Non-empty values, each once, in the order given.
    static func clean(_ values: [String]) -> [String] {
        var out: [String] = []
        for v in values where !v.isEmpty && !out.contains(v) { out.append(v) }
        return out
    }

    enum CodingKeys: String, CodingKey { case topic, kind, vendor, model, tool, tag, baseline }

    /// A string (an older build's one value) or an array of strings; anything else is no filter.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func values(_ key: CodingKeys) -> [String] {
            if let one = (try? c.decodeIfPresent(String.self, forKey: key)) ?? nil { return [one] }
            if let many = (try? c.decodeIfPresent([LossyString].self, forKey: key)) ?? nil {
                return many.compactMap { $0.value }
            }
            return []
        }
        self.init(topic: values(.topic), kind: values(.kind), vendor: values(.vendor), model: values(.model),
                  tool: values(.tool), tag: values(.tag), baseline: values(.baseline))
    }

    /// One value is written as a plain string, so an older build still reads it; several as an array.
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        func put(_ values: [String], _ key: CodingKeys) throws {
            if values.count == 1 { try c.encode(values[0], forKey: key) }
            else if values.count > 1 { try c.encode(values, forKey: key) }
        }
        try put(topic, .topic); try put(kind, .kind); try put(vendor, .vendor); try put(model, .model)
        try put(tool, .tool); try put(tag, .tag); try put(baseline, .baseline)
    }

    public var isEmpty: Bool { self == LibraryFilters() }

    /// How many values are ticked across every facet.
    public var valueCount: Int { Self.facetNames.reduce(0) { $0 + self[$1].count } }

    public subscript(facet: String) -> [String] {
        get {
            switch facet {
            case "topic": return topic
            case "kind": return kind
            case "vendor": return vendor
            case "model": return model
            case "tool": return tool
            case "tag": return tag
            case "baseline": return baseline
            default: return []
            }
        }
        set {
            let v = Self.clean(newValue)
            switch facet {
            case "topic": topic = v
            case "kind": kind = v
            case "vendor": vendor = v
            case "model": model = v
            case "tool": tool = v
            case "tag": tag = v
            case "baseline": baseline = v
            default: break
            }
        }
    }

    public func contains(_ facet: String, _ value: String) -> Bool { self[facet].contains(value) }

    /// Adds the value when it is not ticked, removes it when it is.
    public mutating func toggle(_ facet: String, _ value: String) {
        guard !value.isEmpty else { return }
        var values = self[facet]
        if let i = values.firstIndex(of: value) { values.remove(at: i) } else { values.append(value) }
        self[facet] = values
    }

    /// `--topic X --topic Y --kind Z …`: one flag per value, each value one argument, spaces and all.
    public func arguments() -> [String] {
        var out: [String] = []
        for name in Self.facetNames {
            for v in self[name] { out += ["--\(name)", v] }
        }
        return out
    }
}

/// An array element that is a string, or nothing: a number or null inside the array is dropped, not fatal.
private struct LossyString: Decodable {
    let value: String?
    init(from decoder: Decoder) throws {
        value = try? decoder.singleValueContainer().decode(String.self)
    }
}
