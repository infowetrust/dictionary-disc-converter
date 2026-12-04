// Convert local outlines to SVG using the system's font engine. Fonts remain
// private to this process and never need to be installed.
import CoreText
import Foundation

func number(_ value: CGFloat) -> String {
    String(format: "%.3f", locale: Locale(identifier: "en_US_POSIX"), Double(value))
}
func coordinates(_ p: CGPoint) -> String { "\(number(p.x)) \(number(-p.y))" }

let args = Array(CommandLine.arguments.dropFirst())
let root = URL(fileURLWithPath: args[0], isDirectory: true)
var fonts = [Int: CTFont]()
for pair in args.dropFirst() {
    let fields = pair.split(separator: ":").compactMap { Int($0) }
    let face = fields[0], slot = fields[1]
    if fonts[face] == nil {
        let url = root.appendingPathComponent("pi\(face).ttf")
        if let provider = CGDataProvider(url: url as CFURL), let font = CGFont(provider) {
            fonts[face] = CTFontCreateWithGraphicsFont(font, 1000, nil, nil)
        }
    }
    guard let font = fonts[face] else { continue }
    // PI9 uses a Unicode cmap. The other faces use Windows' symbol cmap.
    var code = UniChar(face == 9 ? slot : 0xf000 + slot)
    var gid = CGGlyph()
    guard CTFontGetGlyphsForCharacters(font, &code, &gid, 1), gid != 0,
          let path = CTFontCreatePathForGlyph(font, gid, nil), !path.isEmpty else { continue }
    var commands = ""
    path.applyWithBlock { pointer in
        let element = pointer.pointee
        let p = element.points
        switch element.type {
        case .moveToPoint: commands += "M" + coordinates(p[0])
        case .addLineToPoint: commands += "L" + coordinates(p[0])
        case .addQuadCurveToPoint:
            commands += "Q" + coordinates(p[0]) + " " + coordinates(p[1])
        case .addCurveToPoint:
            commands += "C" + coordinates(p[0]) + " " + coordinates(p[1]) + " " + coordinates(p[2])
        case .closeSubpath: commands += "Z"
        @unknown default: break
        }
    }
    // Keep natural advance/bearings and a common em box. Expand the viewBox
    // for symbols that protrude past it so large or descending glyphs survive.
    var advance = CGSize.zero
    CTFontGetAdvancesForGlyphs(font, .horizontal, &gid, &advance, 1)
    let bounds = path.boundingBoxOfPath
    let x = min(0, bounds.minX), y = max(800, bounds.maxY)
    let width = max(advance.width, bounds.maxX) - x
    let height = y - min(-200, bounds.minY)
    let box = [x, -y, width, height].map(number).joined(separator: " ")
    let svg = """
    <svg xmlns="http://www.w3.org/2000/svg" width="\(number(width))" height="\(number(height))" viewBox="\(box)">
    <path fill="black" d="\(commands)"/></svg>
    """
    try svg.write(to: root.appendingPathComponent("pi\(face)-\(slot).svg"), atomically: true, encoding: .utf8)
}
