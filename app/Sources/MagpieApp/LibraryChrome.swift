import AppKit
import MagpieCore
import SwiftUI

/// Sets the hosting window's appearance to dark aqua, so the title bar and toolbar match
/// the content. Only this window; the app's other windows keep following the system.
struct DarkWindowAppearance: NSViewRepresentable {
    final class Anchor: NSView {
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            window?.appearance = NSAppearance(named: .darkAqua)
        }
    }

    func makeNSView(context: Context) -> Anchor { Anchor() }
    func updateNSView(_ view: Anchor, context: Context) { view.window?.appearance = NSAppearance(named: .darkAqua) }
}

struct LibrarySectionTitle: View {
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(Signal.mono(10, weight: .semibold))
            .foregroundStyle(Signal.subtle)
    }
}

struct TopicChip: View {
    let label: String
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Text(label)
                .font(Signal.prose(11, weight: .medium))
                .foregroundStyle(hovered ? Signal.accent : Signal.text)
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .background(Capsule().fill(Signal.raised))
                .overlay(Capsule().strokeBorder(Signal.line, lineWidth: 1))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help("Show only notes on this topic")
        .onHover { hovered = $0 }
    }
}

/// Lays chips out left to right and wraps them onto new lines.
struct ChipFlow: Layout {
    var spacing: CGFloat = Signal.Space.xs

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        arrange(width: proposal.width ?? .infinity, subviews: subviews).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let result = arrange(width: bounds.width, subviews: subviews)
        for (index, origin) in result.origins.enumerated() {
            subviews[index].place(at: CGPoint(x: bounds.minX + origin.x, y: bounds.minY + origin.y), proposal: .unspecified)
        }
    }

    private func arrange(width: CGFloat, subviews: Subviews) -> (origins: [CGPoint], size: CGSize) {
        var origins: [CGPoint] = []
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0, widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width { x = 0; y += rowHeight + spacing; rowHeight = 0 }
            origins.append(CGPoint(x: x, y: y))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
            widest = max(widest, x - spacing)
        }
        return (origins, CGSize(width: widest, height: y + rowHeight))
    }
}

/// The card at the top of a note: title, kind, channel, duration, topics, summary and the way back to the original.
struct LibraryHeaderCard: View {
    let header: NoteHeader
    let topicFacets: [Facet]
    let onTopic: (String) -> Void
    let onOpenSource: () -> Void

    private var metaText: String { [header.byline, header.duration].filter { !$0.isEmpty }.joined(separator: " \u{00B7} ") }
    private var hasMeta: Bool { !header.kindLabel.isEmpty || !metaText.isEmpty }

    var body: some View {
        VStack(alignment: .leading, spacing: Signal.Space.md) {
            if hasMeta {
                HStack(spacing: Signal.Space.sm) {
                    if !header.kindLabel.isEmpty {
                        HStack(spacing: 4) {
                            if let icon = kindIcon { Image(systemName: icon).font(.system(size: 10, weight: .semibold)) }
                            Text(header.kindLabel.uppercased()).font(Signal.mono(10, weight: .semibold))
                        }
                        .foregroundStyle(Signal.accent)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(Capsule().fill(Signal.accent.opacity(0.14)))
                        .overlay(Capsule().strokeBorder(Signal.accent.opacity(0.35), lineWidth: 1))
                    }
                    if !metaText.isEmpty {
                        Text(metaText).font(Signal.prose(12)).foregroundStyle(Signal.muted).lineLimit(1)
                    }
                }
            }
            Text(header.title)
                .font(Signal.prose(22, weight: .bold))
                .foregroundStyle(Signal.text)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            if !header.topics.isEmpty {
                ChipFlow {
                    ForEach(header.topics, id: \.self) { slug in
                        TopicChip(label: NoteHeader.topicLabel(slug, facets: topicFacets)) { onTopic(slug) }
                    }
                }
            }
            if !header.summary.isEmpty {
                Text(header.summary)
                    .font(Signal.prose(14))
                    .foregroundStyle(Signal.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            if let source = header.source {
                Button { onOpenSource() } label: { Text("Open source \u{2197}") }
                    .buttonStyle(SignalButton(variant: .primary, size: 13))
                    .help(source.host ?? "")
                    .accessibilityLabel("Open the original in the browser")
            }
        }
        .padding(Signal.Space.lg)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Signal.cardRadius).fill(Signal.surface))
        .overlay(RoundedRectangle(cornerRadius: Signal.cardRadius).strokeBorder(Signal.line, lineWidth: 1))
    }

    private var kindIcon: String? {
        switch header.kind {
        case "video": return "play.rectangle"
        case "article": return "doc.text"
        default: return nil
        }
    }
}
