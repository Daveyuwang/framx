// Where words begin and end in text written without spaces (Chinese, Japanese), with Apple's NaturalLanguage
// tokenizer. Lines of text come one per line on stdin; prints one JSON line per input line:
// {"bounds": [offsets, in Unicode code points as Python counts them, where a word starts or ends]}.
import Foundation
import NaturalLanguage

while let line = readLine() {
    if line.isEmpty { continue }  // a new series starts (media.ask)
    let tokenizer = NLTokenizer(unit: .word)
    tokenizer.string = line
    let kana = line.unicodeScalars.contains { (0x3040...0x30ff).contains($0.value) }
    tokenizer.setLanguage(kana ? .japanese : .simplifiedChinese)
    var bounds = Set<Int>()
    tokenizer.enumerateTokens(in: line.startIndex..<line.endIndex) { range, _ in
        bounds.insert(line.unicodeScalars.distance(from: line.startIndex, to: range.lowerBound))
        bounds.insert(line.unicodeScalars.distance(from: line.startIndex, to: range.upperBound))
        return true
    }
    let data = try! JSONSerialization.data(withJSONObject: ["bounds": bounds.sorted()])
    print(String(data: data, encoding: .utf8)!)
    fflush(stdout)
}
