// A second listen on this Mac, with Apple's own speech model (SpeechTranscriber, macOS 26): an independent
// opinion on what is said, for the captions Whisper's two transcriptions disagree on.
// Usage: listen LOCALE FILE.wav ...  Prints one JSON line per file: {"file", "words": [[text, start, end]]},
// or {"file", "error"}. Exits 3 when the locale's model is not installed (the system installs it, not framx).
import AVFoundation
import Foundation
import Speech

@main
struct Listen {
    static func main() async {
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count >= 2 else {
            FileHandle.standardError.write("usage: listen LOCALE FILE.wav ...\n".data(using: .utf8)!)
            exit(2)
        }
        guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: args[0])),
              await SpeechTranscriber.installedLocales.contains(where: { $0.identifier(.bcp47) == locale.identifier(.bcp47) }) else {
            FileHandle.standardError.write("no installed speech model for \(args[0])\n".data(using: .utf8)!)
            exit(3)
        }
        for path in args.dropFirst() {
            var out: [String: Any] = ["file": path]
            do {
                let transcriber = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [],
                                                    attributeOptions: [.audioTimeRange])
                let file = try AVAudioFile(forReading: URL(fileURLWithPath: path))
                let analyzer = SpeechAnalyzer(modules: [transcriber])
                async let collected: [[Any]] = {
                    var words: [[Any]] = []
                    for try await r in transcriber.results where r.isFinal {
                        for run in r.text.runs {
                            let piece = String(r.text[run.range].characters).trimmingCharacters(in: .whitespaces)
                            guard !piece.isEmpty, let span = run.audioTimeRange else { continue }
                            let s = span.start.seconds, e = span.end.seconds
                            guard s.isFinite, e.isFinite else { continue }
                            words.append([piece, s, e])
                        }
                    }
                    return words
                }()
                do {
                    if let end = try await analyzer.analyzeSequence(from: file) {
                        try await analyzer.finalizeAndFinish(through: end)
                    } else {
                        await analyzer.cancelAndFinishNow()
                    }
                } catch {
                    await analyzer.cancelAndFinishNow()
                    throw error
                }
                out["words"] = try await collected
            } catch {
                out["error"] = "\(error)"
            }
            if let data = try? JSONSerialization.data(withJSONObject: out),
               let line = String(data: data, encoding: .utf8) {
                print(line)
            } else if let fallback = try? JSONSerialization.data(withJSONObject: ["file": path, "error": "non-serializable output"]),
                      let line = String(data: fallback, encoding: .utf8) {
                print(line)
            }
        }
    }
}
