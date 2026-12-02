// Verilen metnin QR kodunu PNG olarak stdout'a yazar.
import CoreImage
import CoreImage.CIFilterBuiltins
import Foundation
import ImageIO
import UniformTypeIdentifiers

guard CommandLine.arguments.count == 2 else { fputs("kullanım: qrcode METİN\n", stderr); exit(2) }
let filter = CIFilter.qrCodeGenerator()
filter.message = Data(CommandLine.arguments[1].utf8)
filter.correctionLevel = "M"
guard let qr = filter.outputImage?.samplingNearest().transformed(by: CGAffineTransform(scaleX: 10, y: 10)),
      let image = CIContext().createCGImage(qr, from: qr.extent) else { exit(1) }
let data = NSMutableData()
guard let dest = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil) else { exit(1) }
CGImageDestinationAddImage(dest, image, nil)
guard CGImageDestinationFinalize(dest) else { exit(1) }
FileHandle.standardOutput.write(data as Data)
