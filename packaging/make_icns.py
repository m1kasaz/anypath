"""Generate a crisp 1024x1024 PNG icon (viewfinder + path slash '/') for AnyPath.app."""

from __future__ import annotations

import os
import sys

import AppKit


def render_icon_png(output_path: str, size: int = 1024) -> None:
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0
    )
    ctx = AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(ctx)

    scale = size / 100.0
    t = AppKit.NSAffineTransform.transform()
    t.scaleBy_(scale)
    t.concat()

    bg_rect = AppKit.NSMakeRect(8, 8, 84, 84)
    bg_path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(bg_rect, 20, 20)
    grad = AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
        AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.07, 0.14, 0.28, 1.0),
        AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.04, 0.48, 0.78, 1.0),
    )
    grad.drawInBezierPath_angle_(bg_path, 45.0)

    AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(1.0, 1.0, 1.0, 0.18).setStroke()
    bg_path.setLineWidth_(1.5)
    bg_path.stroke()

    AppKit.NSColor.whiteColor().setStroke()
    lo, hi = 26.0, 74.0
    arm = 11.5
    rad = 7.6
    lw = 6.4

    def stroke_corner(pts):
        p = AppKit.NSBezierPath.bezierPath()
        p.setLineWidth_(lw)
        p.setLineCapStyle_(AppKit.NSLineCapStyleRound)
        p.setLineJoinStyle_(AppKit.NSLineJoinStyleRound)
        p.moveToPoint_(pts[0])
        p.appendBezierPathWithArcFromPoint_toPoint_radius_(pts[1], pts[2], rad)
        p.lineToPoint_(pts[2])
        p.stroke()

    stroke_corner([(lo, lo + arm), (lo, lo), (lo + arm, lo)])
    stroke_corner([(hi - arm, lo), (hi, lo), (hi, lo + arm)])
    stroke_corner([(hi, hi - arm), (hi, hi), (hi - arm, hi)])
    stroke_corner([(lo + arm, hi), (lo, hi), (lo, hi - arm)])

    slash = AppKit.NSBezierPath.bezierPath()
    slash.setLineWidth_(6.8)
    slash.setLineCapStyle_(AppKit.NSLineCapStyleRound)
    slash.moveToPoint_((43.0, 35.5))
    slash.lineToPoint_((57.0, 64.5))
    slash.stroke()

    AppKit.NSGraphicsContext.restoreGraphicsState()
    png_data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    png_data.writeToFile_atomically_(output_path, True)


if __name__ == "__main__":
    render_icon_png(sys.argv[1], 1024)
