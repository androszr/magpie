import Foundation

/// The ways to narrow the list: at most one value each.
public struct LibraryFilters: Equatable, Codable {
    public var topic: String?
    public var kind: String?
    public var vendor: String?
    public var model: String?
    public var tool: String?
    public var tag: String?
    public var baseline: String?

    public init(topic: String? = nil, kind: String? = nil, vendor: String? = nil, model: String? = nil,
                tool: String? = nil, tag: String? = nil, baseline: String? = nil) {
        self.topic = topic; self.kind = kind; self.vendor = vendor; self.model = model
        self.tool = tool; self.tag = tag; self.baseline = baseline
    }

    public static let facetNames = ["topic", "kind", "vendor", "model", "tool", "tag", "baseline"]

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func value(_ key: CodingKeys) -> String? {
            let v = (try? c.decodeIfPresent(String.self, forKey: key)) ?? nil
            return (v?.isEmpty ?? true) ? nil : v
        }
        self.init(topic: value(.topic), kind: value(.kind), vendor: value(.vendor), model: value(.model),
                  tool: value(.tool), tag: value(.tag), baseline: value(.baseline))
    }

    public var isEmpty: Bool { self == LibraryFilters() }

    public subscript(facet: String) -> String? {
        get {
            switch facet {
            case "topic": return topic
            case "kind": return kind
            case "vendor": return vendor
            case "model": return model
            case "tool": return tool
            case "tag": return tag
            case "baseline": return baseline
            default: return nil
            }
        }
        set {
            let v = (newValue?.isEmpty ?? true) ? nil : newValue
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

    /// `--topic X --kind Y …`: each value stays one argument, spaces and all.
    public func arguments() -> [String] {
        var out: [String] = []
        for name in Self.facetNames {
            if let v = self[name] { out += ["--\(name)", v] }
        }
        return out
    }
}
