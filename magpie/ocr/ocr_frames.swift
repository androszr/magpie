// Magpie's on-device slide reader: Apple Vision text recognition over a video's key frames.
//
// Compiled by magpie/slide_ocr.py with `xcrun swiftc -O` into
// <settings folder>/tools/slide-ocr-<first 16 hex of this file's sha256>/magpie-ocr and reused;
// editing this file changes that key, so the next video builds a new copy.
//
// Reads one JSON object from stdin:
//   {"dir": "<frames folder>", "frames": ["f_0001.jpg", ...], "languages": ["pl-PL", "en-US"]}
// and prints newline-delimited JSON, each line written and flushed as soon as it is ready:
//   {"schema": 1, "languages": [<used>]}                      first, once
//   {"name": "f_0001.jpg", "ms": 312, "lines": [{"text": "...", "confidence": 0.5, "box": [x, y, w, h]}]}
//   {"name": "...", "error": "unreadable" | "bad_name"}       one line per frame, in finishing order
// `box` is normalised 0-1 with the origin at the top-left. A run cut short still leaves every
// finished frame on stdout. It opens only <dir>/<name> for names like f_0001.jpg, writes no file,
// touches no network and reads no environment. A frame that fails is tried once more; its error
// line carries the error text as "detail". Exit 0 when every frame line was written (per-frame
// errors included), 2 on bad stdin. Builds clean in Swift 5 and Swift 6 language modes.
import Foundation
import Vision

let ocrWorkers = 3

func fail(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(2)
}

func validName(_ name: String) -> Bool {
    guard name.hasPrefix("f_"), name.hasSuffix(".jpg") else { return false }
    let digits = name.dropFirst(2).dropLast(4)
    return digits.count >= 4 && digits.allSatisfy { $0 >= "0" && $0 <= "9" }
}

func unit(_ value: Double) -> Double {
    value.isFinite ? min(max(value, 0), 1) : 0
}

/// Everything a worker needs, immutable and Sendable.
struct Reader: Sendable {
    let dir: String
    let languages: [String]

    /// One frame, tried twice: a request made while Vision is still warming up can fail at once.
    func read(_ name: String) -> [String: Any] {
        guard validName(name) else { return ["name": name, "error": "bad_name"] }
        let first = attempt(name)
        guard first["error"] != nil else { return first }
        usleep(250_000)
        return attempt(name)
    }

    private func attempt(_ name: String) -> [String: Any] {
        let url = URL(fileURLWithPath: dir).appendingPathComponent(name)
        let started = Date()
        let req = VNRecognizeTextRequest()
        req.recognitionLevel = .accurate
        req.usesLanguageCorrection = true
        req.automaticallyDetectsLanguage = false
        if !languages.isEmpty {
            req.recognitionLanguages = languages
        }
        do {
            try VNImageRequestHandler(url: url, options: [:]).perform([req])
        } catch {
            return ["name": name, "error": "unreadable", "detail": String(String(describing: error).prefix(300))]
        }
        var lines: [[String: Any]] = []
        for observation in req.results ?? [] {
            guard let candidate = observation.topCandidates(1).first else { continue }
            let bb = observation.boundingBox
            let box = [unit(Double(bb.origin.x)), unit(Double(1 - (bb.origin.y + bb.height))),
                       unit(Double(bb.width)), unit(Double(bb.height))]
            lines.append(["text": candidate.string, "confidence": unit(Double(candidate.confidence)), "box": box])
        }
        return ["name": name, "ms": Int(Date().timeIntervalSince(started) * 1000), "lines": lines]
    }
}

/// Hands out frame indexes and writes one line at a time.
final class Work: @unchecked Sendable {
    private let lock = NSLock()
    private var next = 0
    private let count: Int

    init(count: Int) { self.count = count }

    func take() -> Int? {
        lock.lock(); defer { lock.unlock() }
        guard next < count else { return nil }
        next += 1
        return next - 1
    }

    func emit(_ object: [String: Any]) {
        guard var data = try? JSONSerialization.data(withJSONObject: object) else { return }
        data.append(0x0A)
        lock.lock(); defer { lock.unlock() }
        FileHandle.standardOutput.write(data)   // unbuffered: the line is out at once
    }
}

func run() -> Never {
    if CommandLine.arguments.count > 1 && CommandLine.arguments[1] == "--version" {
        print("1")
        exit(0)
    }
    let stdinData = FileHandle.standardInput.readDataToEndOfFile()
    guard let request = (try? JSONSerialization.jsonObject(with: stdinData)) as? [String: Any],
          let dir = request["dir"] as? String,
          let names = request["frames"] as? [String] else {
        fail("expected {\"dir\": ..., \"frames\": [...]} on stdin")
    }
    let wanted = (request["languages"] as? [String]) ?? []
    let supported = (try? VNRecognizeTextRequest().supportedRecognitionLanguages()) ?? []
    let reader = Reader(dir: dir, languages: wanted.filter { supported.contains($0) })
    let work = Work(count: names.count)
    work.emit(["schema": 1, "languages": reader.languages])
    // The first frame alone: on a cold start Vision takes minutes to warm up, and requests made
    // meanwhile by other workers fail at once.
    if let index = work.take() {
        autoreleasepool {
            work.emit(reader.read(names[index]))
        }
    }
    DispatchQueue.concurrentPerform(iterations: max(1, min(ocrWorkers, names.count))) { _ in
        while let index = work.take() {
            autoreleasepool {
                work.emit(reader.read(names[index]))
            }
        }
    }
    exit(0)
}

run()
