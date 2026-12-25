// Where words begin and end in text written without spaces (Chinese, Japanese), with Apple's NaturalLanguage
// tokenizer. Lines of text come one per line on stdin; prints one JSON line per input line:
// {"bounds": [offsets, in Unicode code points as Python counts them, where a word starts or ends]}.
// With the argument "classes" it prints the kind of each word of a text in English instead: [[start, end, "Noun"], …].
import Foundation
import NaturalLanguage

func classes(_ line: String) -> [[Any]] {
    let tagger = NLTagger(tagSchemes: [.lexicalClass])
    tagger.string = line
    var found: [[Any]] = []
    tagger.enumerateTags(in: line.startIndex..<line.endIndex, unit: .word, scheme: .lexicalClass,
                         options: [.omitWhitespace, .omitPunctuation]) { tag, range in
        found.append([line.unicodeScalars.distance(from: line.startIndex, to: range.lowerBound),
                      line.unicodeScalars.distance(from: line.startIndex, to: range.upperBound), tag?.rawValue ?? ""])
        return true
    }
    return found
}

while let line = readLine() {
    if line.isEmpty { continue }  // a new series starts (media.ask)
    if CommandLine.arguments.contains("classes") {
        print(String(data: try! JSONSerialization.data(withJSONObject: classes(line)), encoding: .utf8)!)
        fflush(stdout)
        continue
    }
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
