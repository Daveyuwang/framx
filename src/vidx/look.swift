// Where the subject is in each image, with Apple Vision. Paths come as arguments or one per line on stdin;
// prints one JSON line per image: {"people": [[x, y, w, h, confidence]], "faces": [[x, y, w, h]],
// "salient": [[x, y, w, h]]}, boxes normalized with the origin at the top left.
import Foundation
import Vision

func box(_ b: CGRect) -> [Double] {
    return [Double(b.origin.x), Double(1 - b.origin.y - b.size.height), Double(b.size.width), Double(b.size.height)]
}

var paths = Array(CommandLine.arguments.dropFirst())
if paths.isEmpty {
    while let line = readLine() {
        if !line.isEmpty { paths.append(line) }
    }
}
for path in paths {
    autoreleasepool {
        let people = VNDetectHumanRectanglesRequest()
        people.upperBodyOnly = false
        let faces = VNDetectFaceRectanglesRequest()
        let attention = VNGenerateAttentionBasedSaliencyImageRequest()
        let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:])
        var out: [String: Any] = ["people": [], "faces": [], "salient": []]
        do {
            try handler.perform([people, faces, attention])
            out["people"] = (people.results ?? []).map { box($0.boundingBox) + [Double($0.confidence)] }
            out["faces"] = (faces.results ?? []).map { box($0.boundingBox) }
            out["salient"] = (attention.results?.first?.salientObjects ?? []).map { box($0.boundingBox) }
        } catch {
            out["error"] = "\(error)"
        }
        let data = try! JSONSerialization.data(withJSONObject: out)
        print(String(data: data, encoding: .utf8)!)
    }
}
