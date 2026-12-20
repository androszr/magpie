import MagpieCore
import SwiftUI

/// A string with the searched words marked; the one rule behind the list rows and the reader.
func highlighted(_ text: String, terms: [String]) -> AttributedString {
    var out = AttributedString()
    for segment in SearchHighlight.segments(text, terms: terms) {
        var run = AttributedString(segment.text)
        if segment.isMatch { run.backgroundColor = Color.yellow.opacity(0.4) }
        out += run
    }
    return out
}
