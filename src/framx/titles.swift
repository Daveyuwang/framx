// Finds text with Apple Vision, or faces with --faces. Reads one image path per line on stdin and prints a JSON line for each:
// the boxes as [[x, y, w, h]], in shares of the image from its top left. A line of text has 1 behind them when Vision is sure of
// its words and it is level, as text that was put on a video is, and else 0.
import Foundation
import Vision

let faces = CommandLine.arguments.contains("--faces")
var paths: [String] = []
while let line = readLine() { paths.append(line) }
var out = [String](repeating: "[]", count: paths.count)
let lock = NSLock(), queue = OperationQueue()
queue.maxConcurrentOperationCount = 2  // more are no faster
for (i, path) in paths.enumerated() {
    queue.addOperation {
        autoreleasepool {
            let read = VNRecognizeTextRequest(), look = VNDetectFaceRectanglesRequest()
            read.usesLanguageCorrection = false
            read.automaticallyDetectsLanguage = true  // or it finds Latin and Chinese only
            try? VNImageRequestHandler(url: URL(fileURLWithPath: path), options: [:]).perform([faces ? look : read])
            let found = (faces ? look.results : read.results as [VNDetectedObjectObservation]?) ?? []
            let boxes = found.map { seen in
                let box = seen.boundingBox, line = seen as? VNRecognizedTextObservation
                let drawn = line.map { ($0.topCandidates(1).first?.confidence ?? 0) >= 0.5
                                       && abs($0.topRight.y - $0.topLeft.y) <= 0.15 * box.height }
                return [box.minX, 1 - box.maxY, box.width, box.height].map { (Double($0) * 10000).rounded() / 10000 }
                    + (drawn.map { [$0 ? 1 : 0] } ?? [])
            }
            let row = String(data: try! JSONSerialization.data(withJSONObject: boxes), encoding: .utf8)!
            lock.withLock { out[i] = row }
        }
    }
}
queue.waitUntilAllOperationsAreFinished()
out.forEach { print($0) }
