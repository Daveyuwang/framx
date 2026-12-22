// Where the faces are in the pictures of a video, with Apple Vision. Takes the width and height of the pictures, and the
// pictures as raw BGRA on stdin. Prints one JSON line per picture: [[x, y, width, height]] as shares of the picture, with
// the origin at the top left. Small faces only show from close up, in overlapping parts of the picture. One picture in five
// gets such a look. Those beside it do too when it shows a small face, now in parts of two sizes, since each misses some.
import CoreVideo
import Foundation
import Vision

let width = Int(CommandLine.arguments[1])!, height = Int(CommandLine.arguments[2])!, size = width * height * 4
let every = 5, batch = 4 * every, whole = [CGRect(x: 0, y: 0, width: 1, height: 1)], large = parts(3), small = parts(5)

func parts(_ n: Int) -> [CGRect] {
    let side = 1 / Double(n) + 0.08, step = (1 - side) / Double(n - 1)
    return (0..<n * n).map { CGRect(x: step * Double($0 % n), y: step * Double($0 / n), width: side, height: side) }
}

final class Picture {
    let pixels = UnsafeMutableRawPointer.allocate(byteCount: size, alignment: 64)
    var faces: [CGRect] = [], looks = 0, crowd = false
    deinit { pixels.deallocate() }

    /// Adds the faces found in some parts of the picture. Of the boxes that share most of their area, the largest counts.
    /// It is a crowd when a face shows away from those already known: at the edge of a large one, it is often a part of that.
    func look(in parts: [CGRect]) {
        var buffer: CVPixelBuffer?
        CVPixelBufferCreateWithBytes(nil, width, height, kCVPixelFormatType_32BGRA, pixels, width * 4, nil, nil, nil, &buffer)
        let requests = parts.map { part -> VNDetectFaceRectanglesRequest in
            let request = VNDetectFaceRectanglesRequest()
            request.regionOfInterest = part
            return request
        }
        do {
            try VNImageRequestHandler(cvPixelBuffer: buffer!, options: [:]).perform(requests)
        } catch {
            FileHandle.standardError.write("\(error)\n".data(using: .utf8)!)
            exit(1)
        }
        let boxes = requests.flatMap { $0.results ?? [] }.map { $0.boundingBox }
        for box in boxes.sorted(by: { $0.width > $1.width }) {
            func beside(_ room: CGFloat) -> Bool {
                faces.contains {
                    let both = $0.insetBy(dx: -room * $0.width, dy: -room * $0.height).intersection(box)
                    return both.width * both.height > 0.4 * box.width * box.height
                }
            }
            if !beside(0) {
                crowd = crowd || looks > 0 && !beside(0.25)
                faces.append(box)
            }
        }
        looks += 1
    }
}

/// Looks at several pictures at once. A picture that stands still is in the row again and again, and is looked at once.
func each(_ pictures: [Picture], _ work: @escaping (Picture) -> Void) {
    let once = pictures.indices.filter { $0 == 0 || pictures[$0] !== pictures[$0 - 1] }.map { pictures[$0] }
    DispatchQueue.concurrentPerform(iterations: once.count) { k in autoreleasepool { work(once[k]) } }
}

var row: [Picture] = [], more = true  // its first picture, and every fifth from there, gets a close look
while more || !row.isEmpty {
    while more && row.count <= batch {
        let next = Picture()
        more = fread(next.pixels, 1, size, stdin) == size
        if more { row.append(row.last.map { memcmp($0.pixels, next.pixels, size) == 0 ? $0 : next } ?? next) }
    }
    each(row.filter { $0.looks == 0 }) { $0.look(in: whole) }
    let firsts = stride(from: 0, to: row.count, by: every).map { row[$0] }
    each(firsts.filter { $0.looks == 1 }) { $0.look(in: small) }
    let done = more ? batch : row.count  // the last one read is the first of the next round
    each((0..<done).filter { k in row[k].looks < 3 && firsts[(k / every)...].prefix(2).contains { $0.crowd } }.map { row[$0] }) {
        if $0.looks == 1 { $0.look(in: small) }
        $0.look(in: large)
        $0.looks = 3
    }
    for picture in row[..<done] {
        let boxes = picture.faces.map { [$0.minX, 1 - $0.maxY, $0.width, $0.height].map { (Double($0) * 1e4).rounded() / 1e4 } }
        print(String(data: try! JSONSerialization.data(withJSONObject: boxes), encoding: .utf8)!)
    }
    row.removeFirst(done)
}
