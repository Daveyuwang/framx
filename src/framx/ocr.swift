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
for path in paths {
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
        print(String(data: data, encoding: .utf8)!)
    }
}
