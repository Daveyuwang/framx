// OCR images with Apple Vision. Paths come as arguments or one per line on stdin; prints one JSON
// line per image: {"file": ..., "lines": [{"text": ..., "conf": ..., "box": [x, y, w, h]}]}
// (box normalized, origin bottom left).
import Foundation
import Vision

var paths = Array(CommandLine.arguments.dropFirst())
if paths.isEmpty {
    while let line = readLine() {
        if !line.isEmpty { paths.append(line) }
    }
}
func recognize(_ path: String) -> String {
    autoreleasepool {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = (ProcessInfo.processInfo.environment["FRAMX_OCR_LANGUAGES"] ?? "en-US")
            .split(separator: ",").map(String.init)
        request.usesLanguageCorrection = true  // fixes caption-font misreads such as "U" for "I"; real words stay as drawn
        let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:])
        var lines: [[String: Any]] = []
        do {
            try handler.perform([request])
            for obs in request.results ?? [] {
                guard let top = obs.topCandidates(1).first else { continue }
                let b = obs.boundingBox
                lines.append(["text": top.string, "conf": top.confidence,
                              "box": [b.origin.x, b.origin.y, b.size.width, b.size.height]])
            }
        } catch {
            lines.append(["error": "\(error)"])
        }
        let data = try! JSONSerialization.data(withJSONObject: ["file": path, "lines": lines])
        return String(data: data, encoding: .utf8)!
    }
}

// Decode in parallel with a bounded queue. Keep correspondence to source frames
// by collecting the observations in input order, including failures.
final class Results: @unchecked Sendable {
    private let lock = NSLock()
    private var lines: [String]

    init(count: Int) { lines = Array(repeating: "", count: count) }
    func store(_ value: String, at i: Int) {
        lock.lock()
        lines[i] = value
        lock.unlock()
    }
    func write() { for line in lines { print(line) } }
}

let queue = OperationQueue()
queue.maxConcurrentOperationCount = 2
for start in stride(from: 0, to: paths.count, by: 64) {
    let batch = paths[start..<min(start + 64, paths.count)]
    let results = Results(count: batch.count)
    for (i, path) in batch.enumerated() {
        queue.addOperation { results.store(recognize(path), at: i) }
    }
    queue.waitUntilAllOperationsAreFinished()
    results.write()
}
