// Renders Magpie's own views, fed sample data, into the README screenshots.
// Run scripts/readme-shots/render.sh, not this file. Args: <settings.json> <index dir> <repo> <out dir>
import AppKit
import MagpieCore
import SwiftUI
import UniformTypeIdentifiers

let args = CommandLine.arguments
let settingsPath = args[1], indexDir = args[2], repo = args[3], outDir = args[4]
let kbDir = (settingsPath as NSString).deletingLastPathComponent + "/kb"

struct NoOpener: NoteOpening { func open(path: String) {} }

struct NoLauncher: PipelineLaunching {
    func launch(input: String, base: String?, onEvent: @escaping (PipelineEvent) -> Void, onExit: @escaping (Int32, Bool, String) -> Void) throws -> PipelineHandle {
        PipelineHandle({})
    }
}

/// Runs the real `bin/magpie` against the sample knowledge base; `ask` gets a canned answer
/// (the real one calls Claude).
final class SampleRunner: LibraryCommandRunning, @unchecked Sendable {
    func run(_ arguments: [String]) async throws -> LibraryOutput {
        if arguments.first == "ask" { return LibraryOutput(stdout: Data(cannedAnswer.utf8), exitCode: 0) }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: repo + "/bin/magpie")
        p.arguments = arguments
        var env = ProcessInfo.processInfo.environment
        env["MAGPIE_SETTINGS"] = settingsPath
        env["MAGPIE_INDEX_DIR"] = indexDir
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        try p.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return LibraryOutput(stdout: data, exitCode: p.terminationStatus)
    }
}

let n1 = kbDir + "/notes/2026-12-18-serving-open-weight-models-on-your-own-gpus.md"
let n2 = kbDir + "/notes/2026-12-14-evaluating-small-models-for-customer-service.md"
let n3 = kbDir + "/notes/2026-12-17-predictable-ai-invoices-budgets-and-caps.md"
let n4 = kbDir + "/notes/2026-12-12-gpu-capacity-planning-for-peak-season.md"
let cannedAnswer = """
{"status": "ok", "mode": "ask",
 "paragraphs": [
  {"text": "Running an open-weight model yourself pays off once volume is steady and high: one team broke even against the hosted API at roughly 40 million tokens a day, with continuous batching deciding the cost per conversation more than raw GPU speed.", "sources": [1]},
  {"text": "Switch one workload at a time, measured against an eval set built from real tickets. A distilled 8B model matched the frontier model on 82% of customer-service intents at a tenth of the cost, and the hardest cases stayed on the hosted model.", "sources": [2, 1]},
  {"text": "Keep the bill predictable while you migrate: prompt caching, per-team budgets and routing cheap requests to a small model brought one forecast within 5%. For peak season, reserve GPUs for the baseline and burst to a hosted API rather than pay for idle hardware.", "sources": [3, 4]}
 ],
 "sources": [
  {"n": 1, "title": "Serving Open-Weight Models on Your Own GPUs: What It Really Costs", "path": "\(n1)", "label": "video \\u00b7 2026-12-18"},
  {"n": 2, "title": "Evaluating Small Models for Customer Service Before You Switch", "path": "\(n2)", "label": "video \\u00b7 2026-12-14"},
  {"n": 3, "title": "Predictable AI Invoices: Budgets, Caps and Caching in Practice", "path": "\(n3)", "label": "article \\u00b7 2026-12-17"},
  {"n": 4, "title": "GPU Capacity Planning for Peak Season", "path": "\(n4)", "label": "article \\u00b7 2026-12-12"}
 ],
 "not_covered": ["Licence terms of each open-weight model"], "uncited": [], "warnings": []}
"""

@MainActor
enum AppContext {
    static let command = PipelineCommand.live()
    static let store: JobsStore = {
        let history = JobHistory(url: URL(fileURLWithPath: NSTemporaryDirectory() + "magpie-shots-history.json"))
        let s = JobsStore(launcher: NoLauncher(), history: history, opener: NoOpener())
        s.applySettings(MagpieSettings(kbDir: kbDir, browser: "chrome", maxParallel: 2, openWhenDone: false))
        s.applyBases(command.loadBases(kbDir: kbDir))
        return s
    }()
    static let library = LibraryStore(runner: SampleRunner(), opener: NoOpener(), kbDir: kbDir,
                                      track: { _, _ in }, defaults: nil)
}

// MARK: sample jobs

@MainActor func sampleJobs() -> [Job] {
    let now = Date()
    func job(_ input: String, _ kind: InputKind, _ state: JobState, title: String?, stage: String?, ago: TimeInterval) -> Job {
        var j = Job(input: input, inputKind: kind, createdAt: now.addingTimeInterval(-ago - 5), state: state)
        j.title = title; j.latestStage = stage; j.startedAt = now.addingTimeInterval(-ago)
        if state.isTerminal { j.finishedAt = now.addingTimeInterval(-ago + 200) }
        return j
    }
    return [
        job("https://www.youtube.com/watch?v=sample00004", .link, .running,
            title: "Fine-Tuning vs. Prompting: A Year of Retail Assistants in Production", stage: "transcribing", ago: 154),
        job("https://www.youtube.com/watch?v=sample00005", .link, .queued, title: nil, stage: nil, ago: 0),
        job("https://example.com/finops/ai-invoices", .link,
            .succeeded(notePath: n3, kind: "article", warnings: []),
            title: "Predictable AI Invoices: Budgets, Caps and Caching in Practice", stage: "done", ago: 3600),
    ]
}

// MARK: capture

typealias WindowImageFn = @convention(c) (CGRect, UInt32, UInt32, UInt32) -> Unmanaged<CGImage>?
let windowImage: WindowImageFn? = {
    guard let sym = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CGWindowListCreateImage") else { return nil }
    return unsafeBitCast(sym, to: WindowImageFn.self)
}()

@MainActor func capture(_ window: NSWindow, shadow: Bool) -> CGImage? {
    if let fn = windowImage {
        // optionIncludingWindow = 8; bestResolution = 8, boundsIgnoreFraming = 1
        let options: UInt32 = shadow ? 8 : (8 | 1)
        if let img = fn(.null, 8, UInt32(window.windowNumber), options)?.takeRetainedValue(), img.width > 10 { return img }
    }
    // Fallback: draw the view hierarchy (no window shadow, no backdrop blur).
    guard let view = window.contentView?.superview ?? window.contentView,
          let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
    view.cacheDisplay(in: view.bounds, to: rep)
    return rep.cgImage
}

func backdrop(_ ctx: CGContext, _ w: CGFloat, _ h: CGFloat) {
    let space = CGColorSpace(name: CGColorSpace.displayP3)!
    let colors = [CGColor(colorSpace: space, components: [0.05, 0.16, 0.13, 1])!,
                  CGColor(colorSpace: space, components: [0.03, 0.06, 0.09, 1])!,
                  CGColor(colorSpace: space, components: [0.09, 0.07, 0.16, 1])!] as CFArray
    let g = CGGradient(colorsSpace: space, colors: colors, locations: [0, 0.55, 1])!
    ctx.drawLinearGradient(g, start: CGPoint(x: 0, y: h), end: CGPoint(x: w, y: 0), options: [])
    let glow = [CGColor(colorSpace: space, components: [0.25, 0.85, 0.55, 0.22])!,
                CGColor(colorSpace: space, components: [0.25, 0.85, 0.55, 0])!] as CFArray
    let rg = CGGradient(colorsSpace: space, colors: glow, locations: [0, 1])!
    ctx.drawRadialGradient(rg, startCenter: CGPoint(x: w * 0.3, y: h * 0.75), startRadius: 0,
                           endCenter: CGPoint(x: w * 0.3, y: h * 0.75), endRadius: max(w, h) * 0.55, options: [])
}

/// Puts a captured window on Magpie's dark backdrop with even margins.
func compose(_ img: CGImage, pad: Int) -> CGImage {
    let w = img.width + pad * 2, h = img.height + pad * 2
    let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                        space: CGColorSpace(name: CGColorSpace.displayP3)!,
                        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    backdrop(ctx, CGFloat(w), CGFloat(h))
    ctx.draw(img, in: CGRect(x: pad, y: pad, width: img.width, height: img.height))
    return ctx.makeImage()!
}

func writePNG(_ img: CGImage, _ name: String) {
    let url = URL(fileURLWithPath: outDir).appendingPathComponent(name)
    let dest = CGImageDestinationCreateWithURL(url as CFURL, UTType.png.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(dest, img, nil)
    CGImageDestinationFinalize(dest)
    print("wrote \(name) \(img.width)x\(img.height)")
}

// MARK: windows

/// The popover sits on a backdrop inside its own window, so its Liquid Glass has something to refract.
struct PopoverShot: View {
    @ObservedObject var store: JobsStore
    var body: some View {
        ZStack {
            Backdrop()
            PopoverView(store: store)
                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(Color.white.opacity(0.14), lineWidth: 1))
                .shadow(color: .black.opacity(0.5), radius: 30, y: 14)
                .padding(70)
        }
        .fixedSize()
    }
}

struct Backdrop: View {
    var body: some View {
        ZStack {
            LinearGradient(colors: [Color(red: 0.05, green: 0.16, blue: 0.13), Color(red: 0.03, green: 0.06, blue: 0.09),
                                    Color(red: 0.09, green: 0.07, blue: 0.16)], startPoint: .topLeading, endPoint: .bottomTrailing)
            RadialGradient(colors: [Color(red: 0.25, green: 0.85, blue: 0.55).opacity(0.35), .clear],
                           center: UnitPoint(x: 0.25, y: 0.2), startRadius: 0, endRadius: 420)
            RadialGradient(colors: [Color(red: 0.55, green: 0.4, blue: 0.95).opacity(0.25), .clear],
                           center: UnitPoint(x: 0.85, y: 0.85), startRadius: 0, endRadius: 380)
        }
    }
}

@MainActor func borderless<V: View>(_ view: V) -> NSWindow {
    let host = NSHostingView(rootView: view)
    host.layoutSubtreeIfNeeded()
    let size = host.fittingSize
    let w = NSWindow(contentRect: NSRect(x: 80, y: 80, width: size.width, height: size.height),
                     styleMask: [.borderless], backing: .buffered, defer: false)
    w.contentView = host
    w.isOpaque = true
    w.hasShadow = false
    w.orderBack(nil)
    return w
}

@MainActor func titled<V: View>(_ view: V, title: String, size: NSSize) -> NSWindow {
    let controller = NSHostingController(rootView: view)
    controller.sceneBridgingOptions = [.toolbars, .title]
    let w = NSWindow(contentViewController: controller)
    w.styleMask = [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView]
    w.title = title
    w.setContentSize(size)
    w.setFrameOrigin(NSPoint(x: 60, y: 60))
    w.orderBack(nil)
    return w
}

@MainActor func after(_ seconds: Double, _ work: @escaping @MainActor () -> Void) {
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { MainActor.assumeIsolated { work() } }
}

// MARK: run

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

MainActor.assumeIsolated {
    let store = AppContext.store
    let library = AppContext.library
    store.jobs = sampleJobs()

    let popover = borderless(PopoverShot(store: store))
    after(1.0) { store.draft = "https://www.youtube.com/watch?v=sample00006" }
    after(2.5) {
        popover.contentView?.layoutSubtreeIfNeeded()
        if let img = capture(popover, shadow: false) { writePNG(img, "popover.png") }
        popover.orderOut(nil)

        let lib = titled(LibraryWindow(library: library, jobs: store), title: "Magpie Library", size: NSSize(width: 1240, height: 780))
        after(2.5) {
            if let row = library.rows.first(where: { $0.path.hasSuffix("serving-open-weight-models-on-your-own-gpus.md") }) {
                library.select(row)
            }
            after(2.5) {
                if let img = capture(lib, shadow: true) { writePNG(compose(img, pad: 60), "library.png") }
                library.tab = .ask
                lib.setContentSize(NSSize(width: 1240, height: 560))
                library.question = "Should we run open-weight models ourselves, and when does it pay off?"
                library.ask()
                after(2.5) {
                    if let img = capture(lib, shadow: true) { writePNG(compose(img, pad: 60), "ask.png") }
                    lib.orderOut(nil)
                    exit(0)
                }
            }
        }
    }
}
app.run()
