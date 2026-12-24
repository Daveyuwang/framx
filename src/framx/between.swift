// Draws pictures between the recorded ones, so that footage played slowly moves on in every frame.
//   between WIDTH HEIGHT PLAN < recorded pictures > one picture for each row of the plan
// The pictures are raw P010. PLAN is a JSON file. Each row has the number of a recorded picture and how far on to the next one, from 0
// to 1. At 0 the recorded picture passes unchanged. Exits with 3 where macOS has no processor for this picture size.
import CoreMedia
import CoreVideo
import Foundation
import VideoToolbox

@available(macOS 15.4, *)
final class Between {
    let width: Int, height: Int, bytes: Int
    let sources: CVPixelBufferPool, results: CVPixelBufferPool, coded: CVPixelBufferPool
    let processor = VTFrameProcessor()
    let transfer: VTPixelTransferSession

    init?(_ width: Int, _ height: Int) throws {
        guard VTFrameRateConversionConfiguration.isSupported, let configuration = VTFrameRateConversionConfiguration(
            frameWidth: width, frameHeight: height, usePrecomputedFlow: false, qualityPrioritization: .normal, revision: .revision1) else { return nil }
        (self.width, self.height, bytes) = (width, height, width * height * 3)
        func pool(_ attributes: [String: Any]) -> CVPixelBufferPool {
            var pool: CVPixelBufferPool?
            CVPixelBufferPoolCreate(nil, nil, attributes as CFDictionary, &pool)
            return pool!
        }
        sources = pool(configuration.sourcePixelBufferAttributes)
        results = pool(configuration.destinationPixelBufferAttributes)
        // Taken for full range both ways, so that no brightness is cut off on the way through RGB.
        coded = pool([kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr10BiPlanarFullRange, kCVPixelBufferWidthKey as String: width,
                      kCVPixelBufferHeightKey as String: height, kCVPixelBufferIOSurfacePropertiesKey as String: [String: Any]()])
        var session: VTPixelTransferSession?
        VTPixelTransferSessionCreate(allocator: nil, pixelTransferSessionOut: &session)
        transfer = session!
        try processor.startSession(configuration: configuration)
    }

    func fresh(_ pool: CVPixelBufferPool) -> CVPixelBuffer {
        var buffer: CVPixelBuffer?
        CVPixelBufferPoolCreatePixelBuffer(nil, pool, &buffer)
        CVBufferSetAttachment(buffer!, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
        // The processor turns an upright picture on its side, and takes it for sRGB on the way back. Any other name would change its levels.
        CVBufferSetAttachment(buffer!, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_sRGB, .shouldPropagate)
        if pool === coded { CVBufferSetAttachment(buffer!, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate) }
        return buffer!
    }

    /// Goes through the rows of a picture as raw video lays them out.
    func rows(_ buffer: CVPixelBuffer, _ each: (UnsafeMutableRawPointer, Int, Int) -> Void) {
        CVPixelBufferLockBaseAddress(buffer, [])
        var at = 0
        for plane in 0..<2 {
            let base = CVPixelBufferGetBaseAddressOfPlane(buffer, plane)!, stride = CVPixelBufferGetBytesPerRowOfPlane(buffer, plane)
            for row in 0..<(plane == 0 ? height : height / 2) {
                each(base + row * stride, at, width * 2)
                at += width * 2
            }
        }
        CVPixelBufferUnlockBaseAddress(buffer, [])
    }

    func frame(_ picture: Data, _ number: Int) -> VTFrameProcessorFrame {
        let buffer = fresh(coded), source = fresh(sources)
        picture.withUnsafeBytes { raw in rows(buffer) { row, at, count in memcpy(row, raw.baseAddress! + at, count) } }
        VTPixelTransferSessionTransferImage(transfer, from: buffer, to: source)
        return VTFrameProcessorFrame(buffer: source, presentationTimeStamp: CMTime(value: CMTimeValue(number), timescale: 30))!
    }

    /// The pictures between two frames, at each of these shares of the way.
    func pictures(_ first: VTFrameProcessorFrame, _ next: VTFrameProcessorFrame, _ shares: [Float]) throws -> [Data] {
        let frames = shares.map { VTFrameProcessorFrame(buffer: fresh(results), presentationTimeStamp: CMTimeMultiplyByFloat64(
            next.presentationTimeStamp - first.presentationTimeStamp, multiplier: Float64($0)) + first.presentationTimeStamp)! }
        guard let parameters = VTFrameRateConversionParameters(sourceFrame: first, nextFrame: next, opticalFlow: nil, interpolationPhase: shares,
                                                               submissionMode: .random,  // or it goes on from the last pair, also past a pause or a cut
                                                               destinationFrames: frames) else { throw CocoaError(.featureUnsupported) }
        let done = DispatchSemaphore(value: 0)
        var failed: Error?
        processor.process(parameters: parameters) { _, error in
            failed = error
            done.signal()
        }
        done.wait()
        if let failed { throw failed }
        return frames.map { frame in
            let buffer = fresh(coded)
            VTPixelTransferSessionTransferImage(transfer, from: frame.buffer, to: buffer)
            var picture = Data(count: bytes)
            picture.withUnsafeMutableBytes { raw in rows(buffer) { row, at, count in memcpy(raw.baseAddress! + at, row, count) } }
            return picture
        }
    }
}

@available(macOS 15.4, *)
func run(_ a: [String]) throws -> Int32 {
    let plan = try JSONDecoder().decode([[Double]].self, from: Data(contentsOf: URL(fileURLWithPath: a[3])))
    guard let between = try Between(Int(a[1])!, Int(a[2])!) else { return 3 }
    let input = FileHandle.standardInput, output = FileHandle.standardOutput
    func read() throws -> Data? {
        var data = Data()
        while data.count < between.bytes {
            guard let more = try input.read(upToCount: between.bytes - data.count), !more.isEmpty else { return nil }
            data.append(more)
        }
        return data
    }
    guard var picture = try read() else { return 1 }
    var next = try read(), number = 0, frames: [Int: VTFrameProcessorFrame] = [:], k = 0
    while k < plan.count {
        try autoreleasepool {  // or every picture of a long shot stays in memory
            while number < Int(plan[k][0]), let following = next {
                (picture, next, number) = (following, try read(), number + 1)
                frames[number - 1] = nil
            }
            let run = plan[k...].prefix { $0[0] == plan[k][0] }.map { Float($0[1]) }, shares = run.filter { $0 > 0 }
            var made: [Data] = []
            if !shares.isEmpty, let following = next {
                for (at, data) in [(number, picture), (number + 1, following)] where frames[at] == nil { frames[at] = between.frame(data, at) }
                made = try between.pictures(frames[number]!, frames[number + 1]!, shares)
            }
            for share in run { try output.write(contentsOf: share > 0 && !made.isEmpty ? made.removeFirst() : picture) }
            k += run.count
        }
    }
    return 0
}

if #available(macOS 15.4, *) {
    do { exit(try run(CommandLine.arguments)) } catch {
        FileHandle.standardError.write(Data("\(error)\n".utf8))
        exit(1)
    }
}
exit(3)
