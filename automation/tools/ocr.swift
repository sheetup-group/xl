// OCR lokal (macOS Vision). Pemakaian: ocr <gambar.png>
// Output: satu baris JSON per teks: {"text":..., "x":..., "y":..., "w":..., "h":...}
// Koordinat dalam piksel gambar, origin kiri-atas.
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1,
      let img = NSImage(contentsOfFile: CommandLine.arguments[1]),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
  FileHandle.standardError.write("usage: ocr <image>\n".data(using: .utf8)!); exit(1)
}
let W = Double(cg.width), H = Double(cg.height)
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = false
try VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
for obs in req.results ?? [] {
  guard let c = obs.topCandidates(1).first else { continue }
  let b = obs.boundingBox
  let o: [String: Any] = ["text": c.string, "x": Int(b.minX * W), "y": Int((1 - b.maxY) * H),
                          "w": Int(b.width * W), "h": Int(b.height * H)]
  let d = try JSONSerialization.data(withJSONObject: o)
  print(String(data: d, encoding: .utf8)!)
}
