import SwiftUI

/// Dark Army's "Signal" design system, lifted for Magpie's popover: the same tokens
/// (dark-army `design-system/tokens.json`), the one button chrome (`SignalButton`, Dark
/// Army's `AlarmOutline`) and the quiet hover fill. Copied, not shared: the two apps
/// build separately.
enum Signal {
    static let canvas = Color(red: 11 / 255, green: 16 / 255, blue: 15 / 255)
    static let surface = Color(red: 20 / 255, green: 28 / 255, blue: 25 / 255)
    static let raised = Color(red: 27 / 255, green: 38 / 255, blue: 33 / 255)
    static let well = Color(red: 14 / 255, green: 21 / 255, blue: 18 / 255)
    static let text = Color(red: 237 / 255, green: 243 / 255, blue: 238 / 255)
    static let muted = Color(red: 162 / 255, green: 178 / 255, blue: 167 / 255)
    static let subtle = Color(red: 127 / 255, green: 145 / 255, blue: 134 / 255)
    static let accent = Color(red: 155 / 255, green: 232 / 255, blue: 168 / 255)
    static let accentInk = Color(red: 11 / 255, green: 33 / 255, blue: 18 / 255)
    static let line = Color(red: 60 / 255, green: 81 / 255, blue: 69 / 255)
    static let control = Color(red: 107 / 255, green: 133 / 255, blue: 115 / 255)
    static let attention = Color(red: 242 / 255, green: 192 / 255, blue: 120 / 255)
    static let danger = Color(red: 255 / 255, green: 152 / 255, blue: 152 / 255)

    enum Space {
        static let xs: CGFloat = 4
        static let sm: CGFloat = 8
        static let md: CGFloat = 12
        static let lg: CGFloat = 16
    }

    static let controlRadius: CGFloat = 6
    static let cardRadius: CGFloat = 10

    static func prose(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .default)
    }

    static func mono(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }
}

/// A `raised` fill under the pointer and while held.
struct QuietHover: ViewModifier {
    var pressed: Bool = false
    @State private var hovered = false

    func body(content: Content) -> some View {
        content
            .background(RoundedRectangle(cornerRadius: Signal.controlRadius)
                .fill(hovered || pressed ? Signal.raised : Color.clear))
            .onHover { hovered = $0 }
    }
}

extension View {
    func quietHover(pressed: Bool = false) -> some View { modifier(QuietHover(pressed: pressed)) }
}

/// The one button chrome: `.primary` (filled accent), `.secondary` (accent outline),
/// `.quiet` (words only, hover fill), `.danger` (outline in danger).
struct SignalButton: ButtonStyle {
    enum Variant { case primary, secondary, quiet, danger }

    var variant: Variant = .secondary
    var size: CGFloat = 12
    var fullWidth = false

    func makeBody(configuration: Configuration) -> some View {
        Chrome(configuration: configuration, variant: variant, size: size, fullWidth: fullWidth)
    }

    private struct Chrome: View {
        let configuration: Configuration
        let variant: Variant
        let size: CGFloat
        let fullWidth: Bool
        @Environment(\.isEnabled) private var isEnabled

        private var color: Color { variant == .danger ? Signal.danger : Signal.accent }
        private var ink: Color { variant == .primary ? Signal.accentInk : (variant == .quiet ? Signal.text : color) }

        var body: some View {
            let label = configuration.label
                .font(Signal.prose(size, weight: .semibold))
                .foregroundStyle(isEnabled ? ink : ink.opacity(0.65))
                .frame(maxWidth: fullWidth ? .infinity : nil)
                .padding(.horizontal, 10)
                .padding(.vertical, variant == .quiet ? 6 : 8)
            Group {
                if variant == .quiet {
                    label.quietHover(pressed: configuration.isPressed && isEnabled)
                } else {
                    label
                        .background(variant == .primary
                            ? (isEnabled ? color : color.opacity(0.3))
                            : color.opacity(0.12))
                        .clipShape(RoundedRectangle(cornerRadius: Signal.controlRadius))
                        .overlay(RoundedRectangle(cornerRadius: Signal.controlRadius)
                            .strokeBorder(isEnabled ? color : color.opacity(0.45), lineWidth: 1))
                        .opacity(configuration.isPressed ? 0.65 : 1)
                }
            }
            .contentShape(Rectangle())
        }
    }
}

/// A full-width menu row: icon, words, a shortcut hint on the right, hover fill.
struct SignalMenuRow: View {
    let icon: String
    let title: String
    var hint: String? = nil
    var tint: Color = Signal.text
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: Signal.Space.sm) {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .medium))
                    .frame(width: 18)
                    .foregroundStyle(hovered ? Signal.accent : Signal.muted)
                Text(title)
                    .font(Signal.prose(13))
                    .foregroundStyle(tint)
                Spacer(minLength: Signal.Space.sm)
                if let hint {
                    Text(hint).font(Signal.mono(11)).foregroundStyle(Signal.subtle)
                }
            }
            .padding(.horizontal, Signal.Space.sm)
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Signal.controlRadius)
                .fill(hovered ? Signal.raised : Color.clear))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}

/// A small square icon button with a hover fill and a tooltip.
struct SignalIconButton: View {
    let icon: String
    let help: String
    var tint: Color = Signal.muted
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(hovered ? Signal.accent : tint)
                .frame(width: 24, height: 24)
                .background(RoundedRectangle(cornerRadius: Signal.controlRadius)
                    .fill(hovered ? Signal.raised : Color.clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(help)
        .onHover { hovered = $0 }
    }
}

// MARK: Liquid Glass

extension Signal {
    /// The tint laid into the popover's glass: a deep Signal green, so the glass reads as
    /// smoked phosphor rather than milky grey over a light menu bar or wallpaper.
    static let glassTint = Color(red: 10 / 255, green: 46 / 255, blue: 28 / 255).opacity(0.55)
    /// A dark smoke over the glass, under the content: keeps the canvas dark (the Signal
    /// look) while the glass still shows the desktop's light at the edges.
    static let glassSmoke = canvas.opacity(0.55)
    /// The darker well inside the glass that holds a running job (content, not glass).
    static let glassWell = Color.black.opacity(0.28)
    /// A quiet capsule fill for buttons that sit on the glass (never glass on glass).
    static let glassChip = Color.white.opacity(0.08)
}

extension View {
    /// Liquid Glass in `shape` on macOS 26 and later, tinted when asked; the opaque
    /// Signal `fallback` fill on older systems, which have no glass material.
    @ViewBuilder
    func magpieGlass<S: Shape>(in shape: S, tint: Color? = nil, fallback: Color) -> some View {
        if #available(macOS 26, *) {
            if let tint {
                self.glassEffect(.regular.tint(tint), in: shape)
            } else {
                self.glassEffect(.regular, in: shape)
            }
        } else {
            self.background(shape.fill(fallback))
        }
    }
}

/// A capsule button that sits on the glass: icon, words and a hover brighten.
struct GlassChipButton: View {
    let icon: String
    let title: String?
    let help: String
    var tint: Color = Signal.text
    let action: () -> Void
    @State private var hovered = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: icon).font(.system(size: 12, weight: .medium))
                if let title {
                    Text(title).font(Signal.prose(12, weight: .medium))
                        .lineLimit(1).fixedSize()
                }
            }
            .foregroundStyle(tint)
            .padding(.horizontal, title == nil ? 0 : 9)
            .frame(minWidth: 32, minHeight: 30)
            .background(Capsule().fill(hovered ? Color.white.opacity(0.16) : Signal.glassChip))
            .overlay(Capsule().strokeBorder(Color.white.opacity(0.10), lineWidth: 1))
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help(help)
        .accessibilityLabel(title ?? help)
        .onHover { hovered = $0 }
    }
}
