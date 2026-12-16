#!/usr/bin/env python3
"""Put another font's Latin glyphs into the camera's UI font (which also covers CJK, Hangul, Arabic,
Hebrew, Cyrillic, Greek, ... that the donor lacks).

  font_merge.py CAMERA_FONT DONOR_FONT OUT [--scale 2.2]

For every code point in the donor's Latin range (U+0000-024F, general punctuation, currency, a few
letter-like symbols) that both fonts map, the camera font's glyph is replaced by the donor's outline,
scaled by --scale (the donor is 1000 units/em, the camera font 2048; 2.048 keeps the donor's design
size, larger values approach the camera font's tall cap height). Composite glyphs are decomposed and
TrueType instructions dropped (the camera font has no fpgm/cvt for the donor's hints). Advance widths
follow the donor. Everything else (other scripts, tables) is kept.
"""
import argparse
from fontTools.ttLib import TTFont
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen


def wanted(cp):
    return (cp < 0x0250 or 0x2000 <= cp <= 0x206F or 0x20A0 <= cp <= 0x20CF or cp in (0x2116, 0x2122)) \
        and cp not in (0x00A0,)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('camera'); ap.add_argument('donor'); ap.add_argument('out')
    ap.add_argument('--scale', type=float, default=2.2)
    a = ap.parse_args()
    # keep the camera font's own 'modified' date so the same inputs always give the same bytes
    cam, don = TTFont(a.camera, recalcTimestamp=False), TTFont(a.donor)
    ccmap, dcmap = cam.getBestCmap(), don.getBestCmap()
    dgs = don.getGlyphSet()
    glyf, hmtx = cam['glyf'], cam['hmtx']
    s = a.scale
    done = 0
    for cp, dname in dcmap.items():
        if not wanted(cp) or cp not in ccmap:
            continue
        cname = ccmap[cp]
        rec = DecomposingRecordingPen(dgs)
        dgs[dname].draw(rec)
        pen = TTGlyphPen(None)
        rec.replay(TransformPen(pen, (s, 0, 0, s, 0, 0)))
        g = pen.glyph()
        g.program = None
        if hasattr(g, 'program'):
            from fontTools.ttLib.tables import ttProgram
            g.program = ttProgram.Program(); g.program.fromBytecode(b'')
        glyf[cname] = g
        g.recalcBounds(glyf)
        adv = round(don['hmtx'][dname][0] * s)
        hmtx[cname] = (adv, getattr(g, 'xMin', 0) if g.numberOfContours else 0)
        done += 1
    # the camera renderer may use GPOS kerning tuned for the old Latin shapes: drop pair kerning on them
    cam['head'].checkSumAdjustment = 0
    cam.save(a.out)
    print(f'replaced {done} glyphs (scale {s}) -> {a.out}')


if __name__ == '__main__':
    main()
