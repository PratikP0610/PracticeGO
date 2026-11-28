import Foundation
import PDFKit
import Vision
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

// ============================================================================
// PracticeGO — Native Apple Vision OCR Helper (Stage 3.5.3)
// ============================================================================

struct OCRBoundingBox: Codable {
    let x: Double
    let y: Double
    let width: Double
    let height: Double
    let coordinateSystem: String // "normalized_lower_left"
}

struct OCRLine: Codable {
    let lineNumber: Int
    let text: String
    let confidence: Float
    let boundingBox: [Double] // [x, y, w, h] normalized lower-left
}

struct OCRPageResult: Codable {
    let pageNumber: Int // 1-indexed
    let width: Double   // points
    let height: Double  // points
    let status: String  // "completed", "no_text", or "error"
    let rawText: String
    let lineCount: Int
    let lines: [OCRLine]
    let renderTimeMs: Double
    let recognizeTimeMs: Double
    let totalPageTimeMs: Double
    let meanConfidence: Float
    let errorMessage: String?
}

struct OCRDocumentResult: Codable {
    let engine: String
    let engineVersion: String
    let osVersion: String
    let dpi: Int
    let usesLanguageCorrection: Bool
    let recognitionLevel: String
    let totalPages: Int
    let pagesWithText: Int
    let totalLines: Int
    let totalDurationMs: Double
    let peakRssBytes: UInt64
    let pageLevelFailures: [Int]
    let pages: [OCRPageResult]
}

func getMemoryRSS() -> UInt64 {
    var info = mach_task_basic_info()
    var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / 4)
    let kerr: kern_return_t = withUnsafeMutablePointer(to: &info) { ptr in
        ptr.withMemoryRebound(to: integer_t.self, capacity: 1) { intPtr in
            task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), intPtr, &count)
        }
    }
    return kerr == KERN_SUCCESS ? UInt64(info.resident_size) : 0
}

func printUsageAndExit() -> Never {
    let usage = """
    Usage: practicego-vision <pdf_path> [options]
    Options:
      --dpi <int>                  Rendering resolution in DPI (default: 200)
      --language-correction <bool> Enable Vision language correction (default: true)
      --recognition-level <str>    accurate | fast (default: accurate)
      --render-page <int>          Render a single page (1-based index)
      --crop <x,y,w,h>             Crop normalized lower-left box [x, y, w, h]
      --output-image <path>        Destination path for rendered/cropped PNG image
    """
    fputs(usage + "\n", stderr)
    exit(1)
}

// 1. Parse Arguments
var pdfPath: String?
var dpi: Int = 200
var usesLanguageCorrection: Bool = true
var recognitionLevelStr: String = "accurate"
var renderPageNum: Int? = nil
var cropBoxStr: String? = nil
var outputImagePath: String? = nil

var i = 1
while i < CommandLine.arguments.count {
    let arg = CommandLine.arguments[i]
    if arg == "--dpi" && i + 1 < CommandLine.arguments.count {
        dpi = Int(CommandLine.arguments[i + 1]) ?? 200
        i += 2
    } else if arg == "--language-correction" && i + 1 < CommandLine.arguments.count {
        usesLanguageCorrection = (CommandLine.arguments[i + 1].lowercased() == "true")
        i += 2
    } else if arg == "--recognition-level" && i + 1 < CommandLine.arguments.count {
        recognitionLevelStr = CommandLine.arguments[i + 1].lowercased()
        i += 2
    } else if arg == "--render-page" && i + 1 < CommandLine.arguments.count {
        renderPageNum = Int(CommandLine.arguments[i + 1])
        i += 2
    } else if arg == "--crop" && i + 1 < CommandLine.arguments.count {
        cropBoxStr = CommandLine.arguments[i + 1]
        i += 2
    } else if arg == "--output-image" && i + 1 < CommandLine.arguments.count {
        outputImagePath = CommandLine.arguments[i + 1]
        i += 2
    } else if !arg.hasPrefix("--") && pdfPath == nil {
        pdfPath = arg
        i += 1
    } else {
        printUsageAndExit()
    }
}

guard let targetPath = pdfPath else {
    printUsageAndExit()
}

// Check file exists
guard FileManager.default.fileExists(atPath: targetPath) else {
    let errJson = "{\"error\": \"File not found\", \"path\": \"\(targetPath)\"}"
    fputs(errJson + "\n", stderr)
    exit(1)
}

// 2. Open PDF
let fileUrl = URL(fileURLWithPath: targetPath)
guard let doc = PDFDocument(url: fileUrl) else {
    let errJson = "{\"error\": \"Could not load PDF document\", \"path\": \"\(targetPath)\"}"
    fputs(errJson + "\n", stderr)
    exit(1)
}

// ============================================================================
// Single Page / Region Render Mode
// ============================================================================
if let targetPage = renderPageNum, let outPath = outputImagePath {
    guard targetPage >= 1 && targetPage <= doc.pageCount else {
        let errJson = "{\"error\": \"Page number out of range\", \"requested\": \(targetPage), \"total\": \(doc.pageCount)}"
        fputs(errJson + "\n", stderr)
        exit(1)
    }

    guard let page = doc.page(at: targetPage - 1) else {
        let errJson = "{\"error\": \"Failed to retrieve PDF page\", \"page\": \(targetPage)}"
        fputs(errJson + "\n", stderr)
        exit(1)
    }

    let mediaBox = page.bounds(for: .mediaBox)
    let scale = CGFloat(dpi) / 72.0
    let targetWidth = Int(mediaBox.width * scale)
    let targetHeight = Int(mediaBox.height * scale)

    let colorSpace = CGColorSpaceCreateDeviceRGB()
    let bitmapInfo = CGImageAlphaInfo.premultipliedLast.rawValue
    guard let context = CGContext(
        data: nil,
        width: targetWidth,
        height: targetHeight,
        bitsPerComponent: 8,
        bytesPerRow: 0,
        space: colorSpace,
        bitmapInfo: bitmapInfo
    ) else {
        let errJson = "{\"error\": \"Failed to allocate CGContext for rendering\"}"
        fputs(errJson + "\n", stderr)
        exit(1)
    }

    context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: targetWidth, height: targetHeight))
    context.saveGState()
    context.scaleBy(x: scale, y: scale)
    page.draw(with: .mediaBox, to: context)
    context.restoreGState()

    guard var finalImage = context.makeImage() else {
        let errJson = "{\"error\": \"Failed to create CGImage from context\"}"
        fputs(errJson + "\n", stderr)
        exit(1)
    }

    // Apply crop if requested: cropBoxStr is "x,y,w,h" normalized lower-left
    if let cropStr = cropBoxStr {
        let parts = cropStr.split(separator: ",").compactMap { Double($0.trimmingCharacters(in: .whitespaces)) }
        if parts.count == 4 {
            let bx = parts[0]
            let by = parts[1]
            let bw = parts[2]
            let bh = parts[3]

            let imgW = Double(finalImage.width)
            let imgH = Double(finalImage.height)

            let cropX = max(0.0, bx * imgW)
            let cropY = max(0.0, (1.0 - by - bh) * imgH)
            let cropW = min(imgW - cropX, bw * imgW)
            let cropH = min(imgH - cropY, bh * imgH)

            let cropRect = CGRect(x: cropX, y: cropY, width: cropW, height: cropH)
            if let cropped = finalImage.cropping(to: cropRect) {
                finalImage = cropped
            }
        }
    }

    let destUrl = URL(fileURLWithPath: outPath) as CFURL
    guard let destination = CGImageDestinationCreateWithURL(destUrl, UTType.png.identifier as CFString, 1, nil) else {
        let errJson = "{\"error\": \"Failed to create image destination at path: \(outPath)\"}"
        fputs(errJson + "\n", stderr)
        exit(1)
    }

    CGImageDestinationAddImage(destination, finalImage, nil)
    guard CGImageDestinationFinalize(destination) else {
        let errJson = "{\"error\": \"Failed to finalize PNG image write\"}"
        fputs(errJson + "\n", stderr)
        exit(1)
    }

    let respJson = "{\"status\": \"ok\", \"action\": \"render_page\", \"pageNumber\": \(targetPage), \"width\": \(finalImage.width), \"height\": \(finalImage.height), \"outputPath\": \"\(outPath)\"}"
    print(respJson)
    exit(0)
}

let docStart = DispatchTime.now()
var pageResults: [OCRPageResult] = []
var pageLevelFailures: [Int] = []
var peakRss: UInt64 = 0
var totalLinesAccumulator = 0
var pagesWithTextAccumulator = 0

let recognitionLevel: VNRequestTextRecognitionLevel = (recognitionLevelStr == "fast") ? .fast : .accurate

// 3. Process Pages Sequentially
for pageIdx in 0..<doc.pageCount {
    let pageNum = pageIdx + 1
    var pageResult: OCRPageResult?

    autoreleasepool {
        guard let page = doc.page(at: pageIdx) else {
            pageLevelFailures.append(pageNum)
            pageResult = OCRPageResult(
                pageNumber: pageNum,
                width: 0.0,
                height: 0.0,
                status: "error",
                rawText: "",
                lineCount: 0,
                lines: [],
                renderTimeMs: 0.0,
                recognizeTimeMs: 0.0,
                totalPageTimeMs: 0.0,
                meanConfidence: 0.0,
                errorMessage: "Could not retrieve PDFPage at index \(pageIdx)"
            )
            return
        }

        let mediaBox = page.bounds(for: .mediaBox)
        let pageWidth = Double(mediaBox.width)
        let pageHeight = Double(mediaBox.height)

        // Render Page
        let renderStart = DispatchTime.now()
        let scale = CGFloat(dpi) / 72.0
        let targetWidth = Int(mediaBox.width * scale)
        let targetHeight = Int(mediaBox.height * scale)

        let colorSpace = CGColorSpaceCreateDeviceRGB()
        let bitmapInfo = CGImageAlphaInfo.premultipliedLast.rawValue
        guard let context = CGContext(
            data: nil,
            width: targetWidth,
            height: targetHeight,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: colorSpace,
            bitmapInfo: bitmapInfo
        ) else {
            pageLevelFailures.append(pageNum)
            pageResult = OCRPageResult(
                pageNumber: pageNum,
                width: pageWidth,
                height: pageHeight,
                status: "error",
                rawText: "",
                lineCount: 0,
                lines: [],
                renderTimeMs: 0.0,
                recognizeTimeMs: 0.0,
                totalPageTimeMs: 0.0,
                meanConfidence: 0.0,
                errorMessage: "Failed to create CGContext for rendering"
            )
            return
        }

        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: targetWidth, height: targetHeight))
        context.saveGState()
        context.scaleBy(x: scale, y: scale)
        page.draw(with: .mediaBox, to: context)
        context.restoreGState()

        guard let cgImage = context.makeImage() else {
            pageLevelFailures.append(pageNum)
            pageResult = OCRPageResult(
                pageNumber: pageNum,
                width: pageWidth,
                height: pageHeight,
                status: "error",
                rawText: "",
                lineCount: 0,
                lines: [],
                renderTimeMs: 0.0,
                recognizeTimeMs: 0.0,
                totalPageTimeMs: 0.0,
                meanConfidence: 0.0,
                errorMessage: "Failed to create CGImage from context"
            )
            return
        }
        let renderEnd = DispatchTime.now()
        let renderMs = Double(renderEnd.uptimeNanoseconds - renderStart.uptimeNanoseconds) / 1_000_000.0

        // Recognize Text
        let recStart = DispatchTime.now()
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = recognitionLevel
        request.usesLanguageCorrection = usesLanguageCorrection
        request.recognitionLanguages = ["en-US"]

        let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
        do {
            try handler.perform([request])
        } catch {
            pageLevelFailures.append(pageNum)
            pageResult = OCRPageResult(
                pageNumber: pageNum,
                width: pageWidth,
                height: pageHeight,
                status: "error",
                rawText: "",
                lineCount: 0,
                lines: [],
                renderTimeMs: renderMs,
                recognizeTimeMs: 0.0,
                totalPageTimeMs: renderMs,
                meanConfidence: 0.0,
                errorMessage: "Vision error: \(error.localizedDescription)"
            )
            return
        }
        let recEnd = DispatchTime.now()
        let recMs = Double(recEnd.uptimeNanoseconds - recStart.uptimeNanoseconds) / 1_000_000.0

        let currentRss = getMemoryRSS()
        if currentRss > peakRss { peakRss = currentRss }

        var lines: [OCRLine] = []
        var totalConf: Float = 0.0

        if let observations = request.results {
            for (lineIdx, obs) in observations.enumerated() {
                guard let candidate = obs.topCandidates(1).first else { continue }
                let bbox = [
                    Double(obs.boundingBox.origin.x),
                    Double(obs.boundingBox.origin.y),
                    Double(obs.boundingBox.size.width),
                    Double(obs.boundingBox.size.height)
                ]
                lines.append(OCRLine(
                    lineNumber: lineIdx + 1,
                    text: candidate.string,
                    confidence: candidate.confidence,
                    boundingBox: bbox
                ))
                totalConf += candidate.confidence
            }
        }

        let meanConf = lines.isEmpty ? 0.0 : (totalConf / Float(lines.count))
        let rawText = lines.map { $0.text }.joined(separator: "\n")
        let status = lines.isEmpty ? "no_text" : "completed"

        pageResult = OCRPageResult(
            pageNumber: pageNum,
            width: pageWidth,
            height: pageHeight,
            status: status,
            rawText: rawText,
            lineCount: lines.count,
            lines: lines,
            renderTimeMs: renderMs,
            recognizeTimeMs: recMs,
            totalPageTimeMs: renderMs + recMs,
            meanConfidence: meanConf,
            errorMessage: nil
        )
    }

    if let pr = pageResult {
        pageResults.append(pr)
        totalLinesAccumulator += pr.lineCount
        if pr.lineCount > 0 {
            pagesWithTextAccumulator += 1
        }
    }
}

let docEnd = DispatchTime.now()
let totalDurationMs = Double(docEnd.uptimeNanoseconds - docStart.uptimeNanoseconds) / 1_000_000.0

let osVersionStr = ProcessInfo.processInfo.operatingSystemVersionString

let documentResult = OCRDocumentResult(
    engine: "AppleVision",
    engineVersion: "1.0.0",
    osVersion: osVersionStr,
    dpi: dpi,
    usesLanguageCorrection: usesLanguageCorrection,
    recognitionLevel: recognitionLevelStr,
    totalPages: doc.pageCount,
    pagesWithText: pagesWithTextAccumulator,
    totalLines: totalLinesAccumulator,
    totalDurationMs: totalDurationMs,
    peakRssBytes: peakRss,
    pageLevelFailures: pageLevelFailures,
    pages: pageResults
)

let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted]
if let data = try? encoder.encode(documentResult), let jsonStr = String(data: data, encoding: .utf8) {
    print(jsonStr)
} else {
    fputs("{\"error\": \"JSON encoding failed\"}\n", stderr)
    exit(1)
}

