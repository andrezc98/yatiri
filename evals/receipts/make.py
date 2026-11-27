"""Draw a generic synthetic payment receipt (no wallet name, logo or colour). Test material for the receipt check.

uv run --with pillow python evals/receipts/make.py OUT.png --amount 35.00 --at "2026-11-25 21:10" [--op 00123456] [--note TEXT]
"""

import argparse

from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/Helvetica.ttc"


def draw(out: str, amount: str, at: str, op: str, note: str | None) -> None:
    im = Image.new("RGB", (720, 1100), "#f7f7f5")
    d = ImageDraw.Draw(im)
    big, mid, small = (ImageFont.truetype(FONT, s) for s in (88, 40, 30))
    d.rectangle((0, 0, 720, 160), fill="#3b3b44")
    d.text((48, 52), "Pago enviado", font=mid, fill="white")
    d.text((48, 230), "Monto", font=small, fill="#666")
    d.text((48, 270), f"S/ {amount}", font=big, fill="#111")
    rows = [("Fecha y hora", at), ("Para", "Tienda"), ("N.º de operación", op)]
    y = 440
    for k, v in rows:
        d.text((48, y), k, font=small, fill="#666")
        d.text((48, y + 40), v, font=mid, fill="#111")
        y += 130
    if note:
        d.text((48, y + 20), note, font=small, fill="#111")
    d.text((48, 1040), "Comprobante sintético para pruebas", font=small, fill="#999")
    im.save(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--amount", required=True)
    ap.add_argument("--at", required=True)
    ap.add_argument("--op", default="00481230")
    ap.add_argument("--note")
    a = ap.parse_args()
    draw(a.out, a.amount, a.at, a.op, a.note)
