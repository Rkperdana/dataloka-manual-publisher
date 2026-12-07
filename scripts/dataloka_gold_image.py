#!/usr/bin/env python3
"""Generate an original Dataloka daily gold-price featured image (1200x675 JPEG)."""
from __future__ import annotations
from io import BytesIO
from datetime import date
from PIL import Image, ImageDraw, ImageFont

SIZE = (1200, 675)
NAVY = (19, 40, 86)
LIGHT = (179, 220, 253)
WHITE = (245, 249, 253)
GOLD = (233, 189, 95)
PANEL = (31, 61, 113)
MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
          'Agustus', 'September', 'Oktober', 'November', 'Desember')


def font(size, bold=False):
    try:
        return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans' +
                                  ('-Bold' if bold else '') + '.ttf', size)
    except OSError:
        return ImageFont.load_default()


def rupiah(value):
    return 'Rp' + f'{value:,}'.replace(',', '.')


def render(snapshot: dict, today: date, previous=None) -> bytes:
    prices = {brand: snapshot[brand]['weights']['1.0']['sell']
              for brand in ('ANTAM', 'UBS')}
    im = Image.new('RGB', SIZE, NAVY)
    dr = ImageDraw.Draw(im)
    for y in range(SIZE[1]):
        fraction = y / SIZE[1]
        dr.line([(0, y), (1199, y)], fill=(19 + int(7 * fraction),
                                          40 + int(11 * fraction),
                                          86 + int(16 * fraction)))
    # Decorative coin outlines, not a product photo or licensed logo.
    for x, y, r in ((1090, 78, 165), (1145, 115, 135), (1035, 35, 120)):
        dr.ellipse((x-r, y-r, x+r, y+r), outline=(65, 90, 121), width=2)
    dr.rounded_rectangle((52, 34, 239, 82), 12, fill=(35, 70, 125))
    dr.text((69, 44), 'DATALOKA.ID', font=font(23, True), fill=LIGHT)
    dr.text((55, 122), 'HARGA EMAS', font=font(72, True), fill=WHITE)
    dr.text((59, 212), 'ANTAM DAN UBS DI PEGADAIAN',
            font=font(30, True), fill=GOLD)
    dr.text((59, 268), f'{today.day} {MONTHS[today.month - 1]} {today.year}',
            font=font(24), fill=LIGHT)
    for brand, box in (('ANTAM', (55, 338, 580, 562)),
                       ('UBS', (614, 338, 1145, 562))):
        x0, y0, x1, y1 = box
        dr.rounded_rectangle(box, 20, fill=PANEL, outline=(69, 102, 147), width=2)
        dr.text((x0+26, y0+24), brand, font=font(31, True), fill=GOLD)
        dr.text((x0+26, y0+86), rupiah(prices[brand]),
                font=font(45, True), fill=WHITE)
        dr.text((x0+28, y0+157), 'HARGA JUAL / 1 GRAM', font=font(19), fill=LIGHT)
        if previous is not None:
            _, old = previous
            before = old[brand]['weights']['1.0']['sell']
            diff = prices[brand] - before
            label = ('NAIK ' if diff > 0 else 'TURUN ' if diff < 0 else 'TETAP ')
            label += rupiah(abs(diff)) if diff else ''
            dr.text((x1-28, y0+30), label, font=font(17, True),
                    fill=(255, 211, 156) if diff > 0 else LIGHT, anchor='ra')
    dr.line((55, 599, 1145, 599), fill=(78, 111, 158), width=2)
    dr.text((55, 619), 'SUMBER HARGA: GALERI 24', font=font(18), fill=LIGHT)
    dr.text((1145, 619), 'VISUAL DATA • BUKAN FOTO PRODUK',
            font=font(15), fill=LIGHT, anchor='ra')
    out = BytesIO()
    for quality in (87, 78, 68, 58):
        out.seek(0)
        out.truncate(0)
        im.save(out, format='JPEG', quality=quality, optimize=True, progressive=True)
        if out.tell() <= 500_000:
            return out.getvalue()
    raise RuntimeError('Gambar featured melebihi 500 KB')


# Fixed calendar rotation. It starts with the first approved photo on 29 Nov.
from pathlib import Path
PHOTO_DIR = Path(__file__).resolve().parents[1] / 'assets' / 'gold'
PHOTO_START = date(2026, 11, 29)


def photo_for_date(today: date, directory: Path | None = None) -> Path | None:
    directory = PHOTO_DIR if directory is None else directory
    files = [directory / f'{i:02}.jpg' for i in range(1, 8)]
    if not all(p.is_file() for p in files):
        # Keep the existing publisher operational until all approved assets arrive.
        return None
    return files[(today - PHOTO_START).days % len(files)]


def photo_bytes(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) > 500_000:
        raise ValueError('Foto emas melebihi 500 KB')
    with Image.open(BytesIO(data)) as image:
        if image.format != 'JPEG' or image.size != SIZE:
            raise ValueError('Foto emas wajib JPEG 1200x675')
        image.verify()
    return data
