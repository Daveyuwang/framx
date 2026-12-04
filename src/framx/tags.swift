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
            out["text"] = (text.results ?? []).compactMap { $0.topCandidates(1).first }.filter { $0.confidence >= 0.5 }.map { $0.string }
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
