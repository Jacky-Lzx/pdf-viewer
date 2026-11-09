#!/usr/bin/env python3
"""Linked glyphs sharing a text run, alpha, quads, paths and a nested form."""
from pathlib import Path


def make_pdf():
    content = b"""BT /F1 24 Tf 40 240 Td (AB CD EF GH) Tj ET
0 0 0 rg 80 236 3 3 re f
BT /F1 20 Tf 40 200 Td (No color) Tj ET
q /GS gs BT /F1 20 Tf 40 160 Td (Alpha link) Tj ET Q
BT /F1 20 Tf 40 120 Td (Quad gap end) Tj ET
q 1 0 0 1 40 65 cm /Form Do Q
BT /F1 16 Tf 40 25 Td (Unlinked body text) Tj ET
"""
    form = b"BT /F1 20 Tf 0 0 Td (Form link) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"""<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 300]
/Resources << /Font << /F1 5 0 R >> /ExtGState << /GS << /ca 0.4 /CA 0.4 >> >> /XObject << /Form 6 0 R >> >>
/Contents 4 0 R /Annots [
<< /Subtype /Link /Rect [78 235 115 265] /Border [0 0 1] /C [1 0 0] /Dest [3 0 R /Fit] >>
<< /Subtype /Link /Rect [118 235 148 265] /Border [0 0 1] /C [0 1 0] /Dest [3 0 R /Fit] >>
<< /Subtype /Link /Rect [39 195 120 220] /Border [0 0 0] /A << /S /URI /URI (https://example.com) >> >>
<< /Subtype /Link /Rect [39 155 130 180] /Border [0 0 0] /C [1 0 0] /Dest [3 0 R /Fit] >>
<< /Subtype /Link /Rect [39 115 155 140] /QuadPoints [39 140 82 140 39 115 82 115 121 140 155 140 121 115 155 115] /Border [0 0 0] /C [1 0 0] /Dest [3 0 R /Fit] >>
<< /Subtype /Link /Rect [39 60 130 85] /Border [0 0 0] /C [0 0 1] /Dest [3 0 R /Fit] >>
] >>""",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>",
        f"<< /Type /XObject /Subtype /Form /BBox [0 -5 100 25] /Resources << /Font << /F1 5 0 R >> >> /Length {len(form)} >>\nstream\n".encode() + form + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.7\n")
    offsets = [0]
    for number, item in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + item + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return output


if __name__ == "__main__":
    (Path(__file__).resolve().parent.parent / "tests/fixtures/link-text.pdf").write_bytes(make_pdf())
