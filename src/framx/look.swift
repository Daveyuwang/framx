// Where the subject is in each image, with Apple Vision. Reads one path per line on stdin and answers each at once with
// a JSON line: {"people": [[x, y, w, h, confidence]], "faces": [[x, y, w, h]], "salient": [[x, y, w, h]]}, boxes
// normalized with the origin at the top left. A blank line starts the images of another clip. After --whole each line
// also says what a crop has to leave whole, looked for in every fourth image of a clip: "screen", true for a slide, a
// page of text or a screen recording, and "text", the left and right edge of the titles and captions in the picture. Every
// other image with neither these nor people has "names", the boxes of the lines on signs and things.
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

/// The text in an image, in the parts that Vision reads it in.
func parts(_ handler: VNImageRequestHandler) throws -> [CGRect] {
    let read = VNRecognizeTextRequest()
    read.usesLanguageCorrection = false
    read.minimumTextHeight = 0.04
    read.recognitionLanguages = ["zh-Hans", "en-US"]  // in this order it finds lines of either
    try handler.perform([read])
    return (read.results ?? []).map { $0.boundingBox }
}

/// The lines of text that these parts belong to. Vision can miss a word between two of them.
func lines(_ parts: [CGRect]) -> [CGRect] {
    var lines: [CGRect] = []
    for part in parts {
        if let k = lines.firstIndex(where: { abs($0.midY - part.midY) < min($0.height, part.height) / 2
                                             && max($0.minX, part.minX) - min($0.maxX, part.maxX) < 0.25 }) {
            lines[k] = lines[k].union(part)
        } else {
            lines.append(part)
        }
    }
    return lines
}

/// The left and right edge of the titles and captions in an image, with a little air: wide lines in the middle, unlike signs and
/// logos, and on a plain ground any that Vision reads in one piece and that takes up half the picture.
func titles(_ parts: [CGRect], plain: Bool) -> [Double] {
    let half = lines(parts).filter { $0.width >= 0.2 && abs($0.midX - 0.5) <= 0.08 }.map { max(0.5 - $0.minX, $0.maxX - 0.5) }.max()
    let wide = plain ? parts.filter { $0.width >= 0.5 } : []
    let edges = wide.flatMap { [$0.minX, $0.maxX] } + (half.map { [0.5 - $0, 0.5 + $0] } ?? [])
    return edges.isEmpty ? [] : [max(0, Double(edges.min()!) - 0.01), min(1, Double(edges.max()!) + 0.01)]
}

/// The boxes of the lines of text in an image, such as a sign or the name on a product, each around its words and numbers. A
/// single letter beside them can be a lamp or a screw.
func names(_ handler: VNImageRequestHandler) throws -> [[Double]] {
    let read = VNRecognizeTextRequest()
    read.usesLanguageCorrection = false
    read.minimumTextHeight = 0.05
    read.automaticallyDetectsLanguage = true  // it is surer of slanted letters than with a list of languages
    try handler.perform([read])
    return (read.results ?? []).compactMap { line in
        guard let text = line.topCandidates(1).first, text.confidence >= 0.5 else { return nil }
        var around = CGRect.null
        text.string.enumerateSubstrings(in: text.string.startIndex..., options: .byWords) { word, range, _, _ in
            if let word, word.count > 1 || word.unicodeScalars.allSatisfy({ $0.value >= 0x2E80 || "1"..."9" ~= $0 }),
               let part = try? text.boundingBox(for: range)?.boundingBox { around = around.union(part) }
        }
        return around.isNull ? nil : box(around)
    }
}

let whole = CommandLine.arguments.contains("--whole")
setvbuf(stdout, nil, _IOLBF, 0)
var k = -1, screen = false, text: [Double] = []
while let path = readLine() {
    k += 1
    if path.isEmpty { (k, screen, text) = (-1, false, []) }
    else { autoreleasepool {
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
                let plain = background(image) >= 0.25
                screen = plain ? try isScreen(handler) : false
                let read = screen ? [] : try parts(handler)
                screen = screen || lines(read.filter { $0.width >= 0.1 }).count >= 8  // a page, and not the keys of a keyboard
                text = screen ? [] : titles(read, plain: plain)
            }
            if whole { out.merge(["screen": screen, "text": text]) { $1 } }
            if whole && k % 2 == 0 && !screen && text.isEmpty && (people.results ?? []).isEmpty && (faces.results ?? []).isEmpty {
                out["names"] = try names(handler)
            }
        } catch {
            out["error"] = "\(error)"
        }
        let data = try! JSONSerialization.data(withJSONObject: out)
        print(String(data: data, encoding: .utf8)!)
    } }
}
