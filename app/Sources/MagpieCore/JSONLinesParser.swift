import Foundation

public enum ParsedLine: Equatable {
    case event(PipelineEvent)
    case unparseable(String)
}

/// Splits a byte stream into lines and decodes each as a pipeline event.
/// Buffers bytes (never a partial String), so a chunk may end anywhere.
public struct JSONLinesParser {
    private var buffer = Data()

    public init() {}

    public mutating func feed(_ data: Data) -> [ParsedLine] {
        buffer.append(data)
        var out: [ParsedLine] = []
        while let newline = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<newline]
            buffer = Data(buffer[buffer.index(after: newline)...])
            if let parsed = Self.parse(Data(line)) { out.append(parsed) }
        }
        return out
    }

    public mutating func finish() -> [ParsedLine] {
        defer { buffer = Data() }
        guard let parsed = Self.parse(buffer) else { return [] }
        return [parsed]
    }

    private static func parse(_ raw: Data) -> ParsedLine? {
        let text = String(decoding: raw, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return nil }
        if let object = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any],
           let event = PipelineEvent.decode(object) {
            return .event(event)
        }
        return .unparseable(String(text.prefix(200)))
    }
}
