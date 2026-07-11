#!/usr/bin/env swift

import AppKit
import Foundation
import Vision

struct Options {
    var input: String?
    var output: String?
    var languages = ["ja-JP", "en-US"]
    var customWords = [String]()
    var fast = false
}

func usage() -> Never {
    FileHandle.standardError.write(Data("""
    Usage: swift ocr_apple_vision.swift --input IMAGE [--output OCR.json]
           [--languages ja-JP,en-US] [--custom-words word1,word2] [--fast]
    \n
    """.utf8))
    exit(2)
}

func parseOptions() -> Options {
    var options = Options()
    let arguments = Array(CommandLine.arguments.dropFirst())
    var index = 0

    while index < arguments.count {
        let argument = arguments[index]
        switch argument {
        case "--input":
            index += 1
            guard index < arguments.count else { usage() }
            options.input = arguments[index]
        case "--output":
            index += 1
            guard index < arguments.count else { usage() }
            options.output = arguments[index]
        case "--languages":
            index += 1
            guard index < arguments.count else { usage() }
            options.languages = arguments[index]
                .split(separator: ",")
                .map(String.init)
                .filter { !$0.isEmpty }
        case "--custom-words":
            index += 1
            guard index < arguments.count else { usage() }
            options.customWords = arguments[index]
                .split(separator: ",")
                .map(String.init)
                .filter { !$0.isEmpty }
        case "--fast":
            options.fast = true
        case "--help", "-h":
            usage()
        default:
            FileHandle.standardError.write(Data("Unknown option: \(argument)\n".utf8))
            usage()
        }
        index += 1
    }

    guard options.input != nil else { usage() }
    return options
}

func rounded(_ value: CGFloat, digits: Int = 4) -> Double {
    let factor = pow(10.0, Double(digits))
    return (Double(value) * factor).rounded() / factor
}

func loadCGImage(path: String) throws -> (CGImage, Int, Int) {
    let url = URL(fileURLWithPath: path)
    let displayName = url.lastPathComponent
    guard let image = NSImage(contentsOf: url) else {
        throw NSError(
            domain: "rebuild-editable-pptx",
            code: 1,
            userInfo: [NSLocalizedDescriptionKey: "Could not open image: \(displayName)"]
        )
    }

    var rect = CGRect(origin: .zero, size: image.size)
    guard let cgImage = image.cgImage(forProposedRect: &rect, context: nil, hints: nil) else {
        throw NSError(
            domain: "rebuild-editable-pptx",
            code: 2,
            userInfo: [NSLocalizedDescriptionKey: "Could not decode image pixels: \(displayName)"]
        )
    }
    return (cgImage, cgImage.width, cgImage.height)
}

func main() throws {
    let options = parseOptions()
    let input = URL(fileURLWithPath: options.input!).standardizedFileURL.path
    let (cgImage, imageWidth, imageHeight) = try loadCGImage(path: input)

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = options.fast ? .fast : .accurate
    request.recognitionLanguages = options.languages
    request.usesLanguageCorrection = true
    request.customWords = options.customWords

    if #available(macOS 13.0, *) {
        request.automaticallyDetectsLanguage = false
    }

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    try handler.perform([request])

    let observations = (request.results ?? []).sorted { lhs, rhs in
        let lhsTop = lhs.boundingBox.origin.y + lhs.boundingBox.height
        let rhsTop = rhs.boundingBox.origin.y + rhs.boundingBox.height
        if abs(lhsTop - rhsTop) > 0.01 {
            return lhsTop > rhsTop
        }
        return lhs.boundingBox.origin.x < rhs.boundingBox.origin.x
    }

    var regions = [[String: Any]]()
    for (index, observation) in observations.enumerated() {
        let candidates = observation.topCandidates(3)
        guard let best = candidates.first else { continue }
        let box = observation.boundingBox
        let pixelX = box.origin.x * CGFloat(imageWidth)
        let pixelY = (1.0 - box.origin.y - box.height) * CGFloat(imageHeight)
        let pixelWidth = box.width * CGFloat(imageWidth)
        let pixelHeight = box.height * CGFloat(imageHeight)

        let candidateJSON: [[String: Any]] = candidates.map {
            ["text": $0.string, "confidence": Double($0.confidence)]
        }
        regions.append([
            "id": String(format: "vision-%04d", index + 1),
            "text": best.string,
            "confidence": Double(best.confidence),
            "bbox": [
                "x": rounded(pixelX, digits: 2),
                "y": rounded(pixelY, digits: 2),
                "w": rounded(pixelWidth, digits: 2),
                "h": rounded(pixelHeight, digits: 2),
            ],
            "normalized_bbox": [
                "x": rounded(box.origin.x),
                "y_bottom": rounded(box.origin.y),
                "w": rounded(box.width),
                "h": rounded(box.height),
            ],
            "candidates": candidateJSON,
        ])
    }

    let output: [String: Any] = [
        "engine": "apple-vision",
        "recognition_level": options.fast ? "fast" : "accurate",
        "input": URL(fileURLWithPath: input).lastPathComponent,
        "path_scope": "basename",
        "width": imageWidth,
        "height": imageHeight,
        "languages": options.languages,
        "custom_words": options.customWords,
        "regions": regions,
    ]

    let data = try JSONSerialization.data(
        withJSONObject: output,
        options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
    )
    if let outputPath = options.output {
        let outputURL = URL(fileURLWithPath: outputPath).standardizedFileURL
        try FileManager.default.createDirectory(
            at: outputURL.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
        try data.write(to: outputURL, options: .atomic)
    } else {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
}

do {
    try main()
} catch {
    FileHandle.standardError.write(Data("Apple Vision OCR failed: \(error.localizedDescription)\n".utf8))
    exit(1)
}
