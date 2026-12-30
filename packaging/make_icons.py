"""Genera packaging/assets/icon.png e icon.ico sin depender de una pantalla."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def make_icon(size: int = 512) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Fondo degradado azul -> verde azulado dentro de un cuadrado redondeado
    grad = Image.new("RGBA", (s, s))
    gd = ImageDraw.Draw(grad)
    c1 = (14, 165, 233)
    c2 = (15, 118, 110)
    for y in range(s):
        t = y / max(1, s - 1)
        col = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)) + (255,)
        gd.line([(0, y), (s, y)], fill=col)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 240)
    dark = (11, 37, 64, 255)
    # Cuerpo de cámara
    d.rounded_rectangle([s * 0.17, s * 0.34, s * 0.69, s * 0.68], radius=s * 0.07, fill=white)
    # Objetivo
    cx, cy, r = s * 0.36, s * 0.51, s * 0.105
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=dark)
    r2 = s * 0.055
    d.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=(56, 189, 248, 255))
    # Indicador de grabación
    r3 = s * 0.028
    d.ellipse([s * 0.60 - r3, s * 0.43 - r3, s * 0.60 + r3, s * 0.43 + r3], fill=(251, 113, 133, 255))
    # Lente frontal
    d.rounded_rectangle([s * 0.69, s * 0.43, s * 0.85, s * 0.59], radius=s * 0.04, fill=(255, 255, 255, 235))
    r4 = s * 0.035
    d.ellipse([s * 0.77 - r4, s * 0.51 - r4, s * 0.77 + r4, s * 0.51 + r4], fill=dark)
    # Base
    d.rounded_rectangle([s * 0.33, s * 0.68, s * 0.53, s * 0.74], radius=s * 0.02, fill=(255, 255, 255, 210))
    d.rounded_rectangle([s * 0.24, s * 0.735, s * 0.62, s * 0.805], radius=s * 0.035, fill=(255, 255, 255, 190))
    # Línea decorativa
    d.rounded_rectangle([s * 0.16, s * 0.185, s * 0.42, s * 0.215], radius=s * 0.015, fill=(255, 255, 255, 90))
    return img


def main() -> None:
    here = Path(__file__).resolve().parent
    out = here / "assets"
    out.mkdir(parents=True, exist_ok=True)
    img = make_icon(512)
    img.save(out / "icon.png", "PNG")
    img.save(
        out / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("Iconos generados en", out)


if __name__ == "__main__":
    main()
