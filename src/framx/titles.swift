// Finds text with Apple Vision, or faces with --faces. Reads one image path per line on stdin and prints a JSON line for each:
// the boxes as [[x, y, w, h]], in shares of the image from its top left.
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
            let boxes = found.map { [$0.boundingBox.minX, 1 - $0.boundingBox.maxY, $0.boundingBox.width, $0.boundingBox.height]
                .map { (Double($0) * 10000).rounded() / 10000 } }
            let row = String(data: try! JSONSerialization.data(withJSONObject: boxes), encoding: .utf8)!
            lock.withLock { out[i] = row }
        }
    }
}
queue.waitUntilAllOperationsAreFinished()
out.forEach { print($0) }
