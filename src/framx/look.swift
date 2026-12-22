// Where the subject is in each image, with Apple Vision. Paths come as arguments or one per line on stdin;
// prints one JSON line per image: {"people": [[x, y, w, h, confidence]], "faces": [[x, y, w, h]],
// "salient": [[x, y, w, h]]}, boxes normalized with the origin at the top left. After --whole each line also says what
// a crop has to leave whole, looked for in every fourth image: "screen", true for a slide, a document or a screen
// recording, and "text", the left and right edge of the titles and captions in the picture.
import CoreGraphics
import Foundation
import ImageIO
import Vision

func box(_ b: CGRect) -> [Double] {
    return [Double(b.origin.x), Double(1 - b.origin.y - b.size.height), Double(b.size.width), Double(b.size.height)]
}

/// The share of an image that has its most common colour. A page or an app window has a background, footage has none.
func background(_ image: CGImage) -> Double {
    let w = 160, h = 90
    var pixels = [UInt8](repeating: 0, count: w * h * 4)
    guard let page = CGContext(data: &pixels, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                               space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return 0 }
    page.interpolationQuality = .none
    page.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    var counts = [Int](repeating: 0, count: 43 * 43 * 43)
    for i in stride(from: 0, to: pixels.count, by: 4) {
        counts[(Int(pixels[i]) / 6 * 43 + Int(pixels[i + 1]) / 6) * 43 + Int(pixels[i + 2]) / 6] += 1
    }
    return Double(counts.max()!) / Double(w * h)
}

/// Whether Vision takes an image for a document, a chart or a screenshot rather than for a scene.
func isScreen(_ handler: VNImageRequestHandler) throws -> Bool {
    let labels = VNClassifyImageRequest(), pages: Set = ["document", "screenshot", "printed_page", "chart", "diagram"]
    try handler.perform([labels])
    let sure = { (page: Bool) in (labels.results ?? []).filter { pages.contains($0.identifier) == page }.map { $0.confidence }.max() ?? 0 }
    return sure(true) > sure(false) / 2
}

/// The left and right edge of the titles and captions in an image, with a little air: wide lines in the middle, unlike
/// signs and logos.
func titles(_ handler: VNImageRequestHandler) throws -> [Double] {
    let read = VNRecognizeTextRequest()
    read.usesLanguageCorrection = false
    read.minimumTextHeight = 0.04
    read.recognitionLanguages = ["zh-Hans", "en-US"]  // in this order it finds lines of either
    try handler.perform([read])
    var lines: [CGRect] = []
    for part in (read.results ?? []).map({ $0.boundingBox }) {  // a line can come in parts, without a word between them
        if let k = lines.firstIndex(where: { abs($0.midY - part.midY) < min($0.height, part.height) / 2
                                             && max($0.minX, part.minX) - min($0.maxX, part.maxX) < 0.25 }) {
            lines[k] = lines[k].union(part)
        } else {
            lines.append(part)
        }
    }
    let half = lines.filter { $0.width >= 0.2 && abs($0.midX - 0.5) <= 0.08 }.map { max(0.5 - $0.minX, $0.maxX - 0.5) }.max()
        .map { min(0.5, Double($0) + 0.01) }
    return half.map { [0.5 - $0, 0.5 + $0] } ?? []
}

var paths = Array(CommandLine.arguments.dropFirst())
let whole = paths.first == "--whole"
if whole { paths.removeFirst() }
if paths.isEmpty {
    while let line = readLine() {
        if !line.isEmpty { paths.append(line) }
    }
}
var screen = false, text: [Double] = []
for (k, path) in paths.enumerated() {
    autoreleasepool {
        let people = VNDetectHumanRectanglesRequest()
        people.upperBodyOnly = false
        let faces = VNDetectFaceRectanglesRequest()
        let attention = VNGenerateAttentionBasedSaliencyImageRequest()
        let url = URL(fileURLWithPath: path)
        let handler = VNImageRequestHandler(url: url, options: [:])
        var out: [String: Any] = ["people": [], "faces": [], "salient": []]
        do {
            try handler.perform([people, faces, attention])
            out["people"] = (people.results ?? []).map { box($0.boundingBox) + [Double($0.confidence)] }
            out["faces"] = (faces.results ?? []).map { box($0.boundingBox) }
            out["salient"] = (attention.results?.first?.salientObjects ?? []).map { box($0.boundingBox) }
            if whole && k % 4 == 0, let file = CGImageSourceCreateWithURL(url as CFURL, nil),
               let image = CGImageSourceCreateImageAtIndex(file, 0, nil) {
                screen = background(image) >= 0.25 ? try isScreen(handler) : false
                text = screen ? [] : try titles(handler)
            }
            if whole { out.merge(["screen": screen, "text": text]) { $1 } }
        } catch {
            out["error"] = "\(error)"
        }
        let data = try! JSONSerialization.data(withJSONObject: out)
        print(String(data: data, encoding: .utf8)!)
    }
}
