// What a picture shows, with Apple Vision: scene labels, the text on screen, and how many people and faces.
// Paths come one per line on stdin; prints one JSON line per image:
// {"labels": [[name, confidence]], "text": [lines], "people": n, "faces": n}.
// FRAMX_OCR_LANGUAGES (comma separated, such as "en-US,zh-Hans") sets the languages text is read in.
import Foundation
import Vision

let languages = (ProcessInfo.processInfo.environment["FRAMX_OCR_LANGUAGES"] ?? "en-US").split(separator: ",").map(String.init)
while let path = readLine() {
    if path.isEmpty { continue }
    autoreleasepool {
        let classify = VNClassifyImageRequest()
        let text = VNRecognizeTextRequest()
        text.recognitionLevel = .accurate
        text.recognitionLanguages = languages
        text.usesLanguageCorrection = true
        let people = VNDetectHumanRectanglesRequest()
        let faces = VNDetectFaceRectanglesRequest()
        let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:])
        var out: [String: Any] = ["labels": [], "text": [], "people": 0, "faces": 0]
        do {
            try handler.perform([classify, text, people, faces])
            out["labels"] = (classify.results ?? []).filter { $0.confidence >= 0.3 }.prefix(8).map { [$0.identifier, Double($0.confidence)] }
            let recognized = (text.results ?? []).filter { ($0.topCandidates(1).first?.confidence ?? 0) >= 0.5 }
            out["text"] = recognized.compactMap { $0.topCandidates(1).first?.string }
            // Reserve a fixed caption band above existing text, with room for two lines and a gap.
            out["clear_caption_band"] = !recognized.contains { line in
                let rect = line.boundingBox
                return rect.minY < 0.55 && rect.maxY > 0.25 && rect.maxX > 0.08 && rect.minX < 0.92
            }
            out["lower_third"] = recognized.contains { line in
                let rect = line.boundingBox
                // Vision uses a bottom-left origin. Ignore corner bugs and fine print.
                return rect.minY < 0.30 && rect.maxY > 0.10 && rect.width >= 0.2 &&
                       rect.maxX > 0.15 && rect.minX < 0.85
            }
            out["people"] = (people.results ?? []).filter { $0.confidence >= 0.5 }.count
            out["faces"] = (faces.results ?? []).count
        } catch {
            out["error"] = "\(error)"
        }
        let data = try! JSONSerialization.data(withJSONObject: out)
        print(String(data: data, encoding: .utf8)!)
        fflush(stdout)
    }
}
