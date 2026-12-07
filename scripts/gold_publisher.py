#!/usr/bin/env python3
"""Galeri 24 -> one verified daily Dataloka gold-price news article.

No third-party price API, no made-up movements, no historical backfill,
no WordPress write without explicit --publish and a repository opt-in.
"""
from __future__ import annotations

import argparse
import urllib.error
from datetime import date, datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.request
import urllib.parse
import email.utils
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from gold_reliability import (classify_failure, deterministic_identity, fingerprint,
                              merge_history, reconcile_post, should_skip_remote)
from dataloka_editorial_publisher import WPClient as _WPClient

SOURCE = 'https://galeri24.co.id/harga-emas'
BRANDS = ('GALERI 24', 'ANTAM', 'UBS')
REQUIRED_BRANDS = ('ANTAM', 'UBS')
MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus',
          'September', 'Oktober', 'November', 'Desember')
DAYS = ('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')
ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / 'data' / 'gold-history.json'
HEADER_RE = re.compile(
    r'Diperbarui\s+(?:Senin|Selasa|Rabu|Kamis|Jumat|Sabtu|Minggu)\s*,?\s*'
    r'(\d{1,2})\s+([a-z]+)\s+(20\d{2})\s+'
    r'Harga\s+(.+?)\s+Berat\s+Harga\s+Jual\s+Harga\s+Buyback\b', re.I)
ROW_RE = re.compile(
    r'(?<![\w,])(?P<weight>\d+(?:[.,]\d+)?)\s+(?:gram\s+)?'
    r'Rp\s*(?P<sell>\d[\d.,]*)\s+Rp\s*(?P<buyback>\d[\d.,]*)\b', re.I)


def rupiah(v: int) -> str:
    return 'Rp' + f'{v:,}'.replace(',', '.')


def readable(day: date, weekday=False) -> str:
    body = f'{day.day} {MONTHS[day.month - 1]} {day.year}'
    return f'{DAYS[day.weekday()]}, {body}' if weekday else body


def money(raw: str) -> int | None:
    if not re.fullmatch(r'\d{1,3}(?:\.\d{3})+|\d+', raw):
        return None
    amount = int(raw.replace('.', ''))
    return amount if amount > 0 else None


class SourceDateNotReady(ValueError):
    """Official brand dates are temporarily inconsistent or stale."""


def parse_html(raw: str) -> dict:
    """Parse each independent dated vendor block; avoid cross-vendor dates.

    The public page provides server-rendered text. Headers are constrained to
    Diperbarui <date> Harga <brand> Berat Harga Jual Harga Buyback.
    """
    soup = BeautifulSoup(raw, 'html.parser')
    for tag in soup(['script', 'style', 'noscript']):
        tag.decompose()
    text = ' '.join(soup.stripped_strings)
    headings = list(HEADER_RE.finditer(text))
    if not headings:
        raise ValueError('Format tabel resmi tidak ditemukan; hentikan publikasi')
    parsed = {}
    for idx, match in enumerate(headings):
        name = re.sub(r'\s+', ' ', match.group(4)).upper().strip()
        if name not in BRANDS:
            continue
        if name in parsed:
            raise ValueError('Dua bagian merek ditemukan: ' + name)
        month = next((i for i, val in enumerate(MONTHS, 1)
                      if val.lower() == match.group(2).lower()), None)
        if month is None:
            raise ValueError('Bulan tidak dikenali: ' + match.group(2))
        source_date = date(int(match.group(3)), month, int(match.group(1)))
        section_end = headings[idx + 1].start() if idx + 1 < len(headings) else len(text)
        block = text[match.end():section_end]
        weights = {}
        for row in ROW_RE.finditer(block):
            gram = float(row.group('weight').replace(',', '.'))
            sell = money(row.group('sell'))
            buyback = money(row.group('buyback'))
            if not (0.1 <= gram <= 1000) or gram in weights:
                raise ValueError(f'Gramasi tidak valid/ganda: {name} {gram}')
            if sell is None or buyback is None:
                # A listed but unavailable gramasi makes the source incomplete.
                raise ValueError(f'Harga {gram:g} gram {name} tidak tersedia')
            if not (50_000 <= sell <= 5_000_000_000 and
                    50_000 <= buyback <= 5_000_000_000 and sell >= buyback):
                raise ValueError(f'Harga tidak wajar: {name} {gram}g')
            weights[gram] = {'sell': sell, 'buyback': buyback}
        if len(weights) < 3 or 1.0 not in weights:
            raise ValueError(f'Data {name} tidak lengkap')
        if not 1_000_000 <= weights[1.0]['sell'] <= 10_000_000:
            raise ValueError(f'Harga 1 gram {name} di luar rentang validasi')
        parsed[name] = {'date': source_date.isoformat(),
                        'weights': {str(k): v for k, v in sorted(weights.items())}}
    if not set(REQUIRED_BRANDS).issubset(parsed):
        raise ValueError('Data Antam dan UBS tidak lengkap')
    if len({parsed[brand]['date'] for brand in REQUIRED_BRANDS}) != 1:
        raise SourceDateNotReady('Tanggal pembaruan tiap merek berbeda; jangan terbit: ' +
                                 ', '.join(f"{brand}={parsed[brand]['date']}" for brand in REQUIRED_BRANDS))
    return parsed


def checked_snapshot(snapshot: dict, today: date) -> dict:
    for brand in REQUIRED_BRANDS:
        if snapshot[brand]['date'] != today.isoformat():
            raise SourceDateNotReady(f'Data {brand} belum untuk {today.isoformat()}; sumber={snapshot[brand]["date"]}')
    return snapshot


def read_history(path: Path) -> dict:
    if not path.exists():
        return {'version': 1, 'dates': {}}
    saved = json.loads(path.read_text(encoding='utf-8'))
    if saved.get('version') != 1 or not isinstance(saved.get('dates'), dict):
        raise ValueError('Format riwayat harga tidak dikenal')
    return saved


def find_previous(history: dict, today: date) -> tuple[date, dict] | None:
    days = sorted((date.fromisoformat(k) for k in history['dates']
                   if date.fromisoformat(k) < today), reverse=True)
    for day in days:
        item = history['dates'][day.isoformat()]
        if all(brand in item and '1.0' in item[brand]['weights'] for brand in REQUIRED_BRANDS):
            return day, item
    return None


def movement(new: int, old: int) -> str:
    diff = new - old
    if diff == 0:
        return 'tidak berubah'
    percentage = f'{abs(diff) / old * 100:.2f}'.replace('.', ',')
    return f"{'naik' if diff > 0 else 'turun'} {rupiah(abs(diff))} ({percentage}%)"


def title_movement(snapshot: dict, previous=None):
    """Never infer rise or decline without prior verified observations."""
    if not previous:
        return ''
    _, prior = previous
    changes = {}
    for brand in ('ANTAM', 'UBS'):
        new = snapshot[brand]['weights']['1.0']['sell']
        old = prior[brand]['weights']['1.0']['sell']
        if not old or abs(new / old - 1) > .4:
            raise ValueError('Perubahan harga >40% perlu verifikasi manual')
        changes[brand] = 'Naik' if new > old else 'Turun' if new < old else 'Tetap'
    a, u = changes['ANTAM'], changes['UBS']
    if a == u == 'Turun':
        return 'Sama-sama Turun'
    if a == u == 'Naik':
        return 'Sama-sama Naik'
    if a == u == 'Tetap':
        return 'Tidak Berubah'
    return f'Antam {a}, UBS {u}'


def table_html(snapshot: dict, today: date, observed_at=None, previous=None) -> str:
    """Responsive, WordPress-ready price cards and accessible comparison table."""
    a = snapshot['ANTAM']['weights']
    u = snapshot['UBS']['weights']
    weights = sorted(set(a), key=float)  # Preserve editorial gramasi
    observed = (f' | Data diakses pukul {observed_at:%H.%M} WIB'
                if observed_at else '')
    cards = []
    for brand, name in (('ANTAM', 'Antam'), ('UBS', 'UBS')):
        new = snapshot[brand]['weights']['1.0']['sell']
        color, trend = '#475569', 'Data pembanding belum tersedia'
        if previous:
            prior_date, prior = previous
            old = prior[brand]['weights']['1.0']['sell']
            diff = new - old
            if diff > 0:
                color, trend = '#166534', '▲ Naik ' + rupiah(diff)
            elif diff < 0:
                color, trend = '#b91c1c', '▼ Turun ' + rupiah(-diff)
            else:
                trend = '— Tidak berubah'
            trend += ' vs ' + readable(prior_date)
        cards.append(
            '<div style="flex:1 1 125px;min-width:0;padding:12px;'
            'border:1px solid #dbe3ed;border-radius:12px;background:#ffffff;'
            'color:#132856;box-sizing:border-box;">'
            '<div style="font-size:12px;color:#475569;">' + name + ' · 1 gram</div>'
            '<div style="font-size:clamp(16px,3.5vw,24px);font-weight:700;'
            'line-height:1.4;overflow-wrap:anywhere;font-variant-numeric:tabular-nums;">'
            + rupiah(new) + '</div><div style="font-size:12px;color:' + color
            + ';line-height:1.5;">' + trend + '</div></div>')
    rows = []
    for idx, weight in enumerate(weights):
        label = str(float(weight)).replace('.', ',').removesuffix(',0')
        price_a = rupiah(a[weight]['sell']) if weight in a else '–'
        price_u = rupiah(u[weight]['sell']) if weight in u else '–'
        highlight = float(weight) == 1.0
        background = '#b3dcfd' if highlight else '#f2f6fa' if idx % 2 else '#ffffff'
        cell = ('padding:11px 6px;border-bottom:1px solid #e2e8f0;'
                'background:' + background + ';color:#132856;'
                + ('font-weight:700;' if highlight else 'font-weight:400;'))
        rows.append('<tr><th scope="row" style="' + cell + 'text-align:left;">'
                    + label + ' g</th><td style="' + cell
                    + 'text-align:right;overflow-wrap:anywhere;">' + price_a
                    + '</td><td style="' + cell
                    + 'text-align:right;overflow-wrap:anywhere;">' + price_u + '</td></tr>')
    head = ('background:#132856;color:#ffffff;padding:12px 6px;'
            'font-weight:600;border:0;')
    return (
        '<div class="emas-table" style="width:100%;max-width:100%;margin:20px 0;'
        'padding:14px;border:1px solid #dbe3ed;border-radius:16px;background:#ffffff;'
        'color:#132856;box-sizing:border-box;font-family:inherit;">'
        '<div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">'
        '<span aria-hidden="true" style="display:inline-block;background:#132856;'
        'color:#f4ce72;border-radius:10px;padding:8px 10px;font-size:20px;">&#9679;</span>'
        '<div><h3 style="margin:0;color:#132856;font-size:19px;line-height:1.4;">'
        'Harga Emas Hari Ini</h3><div style="font-size:12px;color:#475569;">'
        + readable(today, True) + observed + '</div></div></div>'
        '<div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:14px;">'
        + ''.join(cards) + '</div>'
        '<div style="border:1px solid #dbe3ed;border-radius:10px;overflow:hidden;">'
        '<table aria-label="Daftar harga jual emas Antam dan UBS" '
        'style="width:100%;max-width:100%;margin:0;table-layout:fixed;'
        'border-collapse:collapse;font-size:clamp(11px,2.7vw,14px);'
        'line-height:1.5;font-variant-numeric:tabular-nums;">'
        '<thead><tr><th scope="col" style="' + head + 'width:22%;text-align:left;">Berat</th>'
        '<th scope="col" style="' + head + 'width:39%;text-align:right;">Antam</th>'
        '<th scope="col" style="' + head + 'width:39%;text-align:right;">UBS</th>'
        '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
        '<p style="margin:10px 0 0;font-size:12px;color:#475569;line-height:1.5;">'
        'Harga jual dalam rupiah. Sumber: Galeri 24, ' + readable(today)
        + observed + '</p></div>')


def comparison_text(a: int, u: int, weight: str) -> str:
    difference = abs(a - u)
    unit = weight.replace('.', ',').removesuffix(',0')
    if a == u:
        return (f'Pada ukuran {unit} gram, emas Antam dan UBS memiliki harga '
                f'jual yang sama, yakni {rupiah(a)}.')
    cheaper = 'Antam' if a < u else 'UBS'
    other = 'UBS' if cheaper == 'Antam' else 'Antam'
    return (f'Pada ukuran {unit} gram, emas Antam dijual {rupiah(a)}, sedangkan '
            f'UBS {rupiah(u)}. Emas {cheaper} lebih murah {rupiah(difference)} '
            f'dibandingkan dengan {other}.')


def make_request(snapshot: dict, today: date, previous=None, observed_at=None) -> dict:
    a, u = snapshot['ANTAM']['weights'], snapshot['UBS']['weights']
    one_a, one_u = a['1.0']['sell'], u['1.0']['sell']
    movement_label = title_movement(snapshot, previous)
    base = f'Harga Emas Antam dan UBS di Pegadaian Hari Ini, {readable(today)}'
    title = base + (', ' + movement_label if movement_label else '')
    time_note = (f'pukul {observed_at:%H.%M} WIB' if observed_at else
                 'pada pemeriksaan hari itu')
    gap = abs(one_a - one_u)
    cheaper = 'Antam' if one_a < one_u else 'UBS' if one_u < one_a else None
    if previous:
        previous_date, previous_data = previous
        old_a = previous_data['ANTAM']['weights']['1.0']['sell']
        old_u = previous_data['UBS']['weights']['1.0']['sell']
        delta_a, delta_u = movement(one_a, old_a), movement(one_u, old_u)
        trend_clause = ({'Sama-sama Turun': 'sama-sama mengalami penurunan',
                         'Sama-sama Naik': 'sama-sama mengalami kenaikan',
                         'Tidak Berubah': 'tidak berubah'}
                        .get(movement_label, 'bergerak berbeda'))
        lead = (f'Harga emas batangan Antam dan UBS yang dipasarkan melalui Pegadaian '
                f'{trend_clause} pada {readable(today, True)} dibandingkan dengan '
                f'data {readable(previous_date)}. Harga emas Antam 1 gram sebesar '
                f'{rupiah(one_a)}, sementara UBS dengan ukuran sama {rupiah(one_u)}.')
        p2 = (f'Berdasarkan daftar harga resmi Galeri 24 yang diakses {time_note}, '
              f'harga emas Antam ukuran 1 gram {delta_a} dibandingkan dengan '
              f'data {readable(previous_date)}. Harga jualnya kini {rupiah(one_a)}.')
        p3 = (f'Pada emas UBS ukuran 1 gram, harganya {delta_u} dibandingkan '
              f'data yang sama. Harga jual produk tersebut sebesar {rupiah(one_u)}.')
    else:
        lead = (f'Harga emas batangan Antam dan UBS yang dipasarkan melalui Pegadaian '
                f'pada {readable(today, True)} masing-masing sebesar {rupiah(one_a)} '
                f'dan {rupiah(one_u)} untuk ukuran 1 gram.')
        p2 = (f'Berdasarkan daftar harga resmi Galeri 24 yang diakses {time_note}, '
              f'harga emas Antam ukuran 1 gram sebesar {rupiah(one_a)}.')
        p3 = (f'Adapun emas UBS ukuran 1 gram dijual {rupiah(one_u)}. Perubahan '
              'dibandingkan perdagangan sebelumnya belum dapat dipastikan karena '
              'data pembanding terverifikasi belum tersedia sehingga perubahan harian belum dapat dihitung.')
    expensive = 'Antam' if cheaper == 'UBS' else 'UBS'
    p4 = (f'Dengan harga tersebut, emas {cheaper} ukuran 1 gram lebih murah '
          f'{rupiah(gap)} dibandingkan {expensive}.' if cheaper else
          f'Harga emas Antam dan UBS ukuran 1 gram sama, yakni {rupiah(one_a)}.')
    p4 += (' Perbedaan harga pada ukuran lainnya tidak selalu sama, sehingga '
           'perbandingan perlu dilakukan menurut berat masing-masing produk.')
    summary = (f'Harga emas Pegadaian hari ini, {readable(today)}: Antam 1 gram '
               f'{rupiah(one_a)} dan UBS {rupiah(one_u)}.' +
               (f' Keduanya {movement_label.lower()}.' if movement_label in
                ('Sama-sama Turun', 'Sama-sama Naik') else '') +
               (f' Selisih harga {rupiah(gap)}.' if gap else
                ' Harga keduanya sama.') +
               ' Simak harga berdasarkan gramasi.')
    observed_phrase = (f'data diakses pukul {observed_at:%H.%M} WIB' if observed_at
                       else 'data resmi yang tersedia')
    # Link only the first lowercase "emas" in the opening paragraph.
    linked_lead = lead.replace('emas', '<a href="https://dataloka.id/tag/emas/">emas</a>', 1)
    if linked_lead == lead:
        raise ValueError('Kata emas tidak ditemukan di paragraf pertama')
    paragraphs = [f'<p><strong>Dataloka.id</strong> - {linked_lead}</p>',
                  f'<p>{p2}</p>', f'<p>{p3}</p>', f'<p>{p4}</p>',
                  '<h2>Perbandingan Harga Emas Antam dan UBS di Pegadaian</h2>']
    for weight in ('0.5', '5.0', '10.0', '100.0'):
        if weight in a and weight in u:
            paragraphs.append('<p>' + comparison_text(a[weight]['sell'],
                                   u[weight]['sell'], weight) + '</p>')
    paragraphs += [
        '<h2>Daftar Harga Emas Antam dan UBS Hari Ini</h2>',
        f'<p>Berikut daftar harga jual emas Antam dan UBS di Pegadaian '
        f'pada {readable(today, True)}, berdasarkan {observed_phrase}. '
        'Harga berikut adalah harga emas batangan, bukan Tabungan Emas.</p>',
        table_html(snapshot, today, observed_at, previous=previous),
        '<h2>Apakah Pembelian Emas di Pegadaian Dikenakan Pajak?</h2>',
        '<p>Menurut Direktorat Jenderal Pajak (DJP), pembelian emas batangan oleh '
        'masyarakat sebagai konsumen akhir tidak dipungut Pajak Penghasilan (PPh) '
        'Pasal 22. Pengecualian ini tidak berarti seluruh jenis pajak dalam setiap '
        'transaksi emas otomatis tidak berlaku.</p>',
        '<p>Ketentuan mengenai pemungutan PPh Pasal 22 pada perdagangan emas '
        'tercantum dalam Peraturan Menteri Keuangan Nomor 51 Tahun 2025 dan '
        'PMK Nomor 52 Tahun 2025, yang mulai berlaku pada 1 Agustus 2025. '
        'Tarif 0,25 persen tetap berlaku untuk transaksi tertentu dalam '
        'rantai usaha emas, sesuai dengan pihak dan jenis transaksinya.</p>',
        '<p>Harga emas yang ditampilkan Galeri 24 dapat berubah sewaktu-waktu '
        'mengikuti sistem penjualan. Pembeli perlu memeriksa harga yang berlaku '
        'sebelum bertransaksi. (RK/D-1)</p>',
        '<p>Sumber harga: Galeri 24</p>',
        '<p>https://galeri24.co.id/harga-emas</p>',
        '<p>Sumber ketentuan pajak: Direktorat Jenderal Pajak</p>',
        '<p>https://www.pajak.go.id/id/siaran-pers/pemerintah-tegaskan-pembelian-emas-oleh-konsumen-akhir-tidak-dipungut-pajak</p>',
    ]
    slug = f'harga-emas-pegadaian-hari-ini-{today.day}-{MONTHS[today.month - 1].lower()}-{today.year}'
    seo_title = f'Harga Emas Pegadaian Hari Ini {readable(today)}'
    if movement_label == 'Sama-sama Turun':
        seo_title += ', Antam dan UBS Turun'
    elif movement_label == 'Sama-sama Naik':
        seo_title += ', Antam dan UBS Naik'
    meta_desc = (f'Harga emas Pegadaian hari ini, {readable(today)}: '
                 f'Antam 1 gram {rupiah(one_a)}, UBS {rupiah(one_u)}. '
                 'Simak daftar harga lengkapnya.')
    if len(meta_desc) > 160:
        raise ValueError('Meta description melebihi 160 karakter')
    req = {
        'request_id': 'emas-pegadaian-' + today.strftime('%Y%m%d'),
        'site': 'dataloka.id', 'operation': 'publish',
        'title': title, 'slug': slug, 'summary': summary,
        'content_html': ''.join(paragraphs), 'category_slug': 'berita',
        'tags': ['Emas', 'Antam', 'UBS', 'Pegadaian', 'Investasi', 'Featured',
                 'Galeri24', 'LogamMulia'],
        'seo': {
            'focus_keyphrase': 'harga emas Pegadaian hari ini',
            'seo_title': seo_title, 'meta_description': meta_desc,
        },
    }
    if len(summary) > 300 or len(title) > 180 or len(slug) > 180:
        raise ValueError('Judul, slug, atau summary terlalu panjang')
    return req


def cover_caption(snapshot: dict, today: date, previous=None) -> str:
    prices = snapshot['ANTAM']['weights']['1.0']['sell'], snapshot['UBS']['weights']['1.0']['sell']
    label = title_movement(snapshot, previous)
    intro = ('Harga emas Antam dan UBS di Pegadaian ' + label.lower() +
             ' pada ' if label in ('Sama-sama Turun', 'Sama-sama Naik') else
             'Harga emas Antam dan UBS di Pegadaian pada ')
    return (intro + readable(today) + ', masing-masing ' +
            rupiah(prices[0]) + ' dan ' + rupiah(prices[1]) + ' per gram.')


def cover_spec(today: date):
    from dataloka_gold_image import photo_for_date
    photo = photo_for_date(today)
    if photo is None:
        raise FileNotFoundError('Tujuh foto emas belum lengkap; hentikan unggahan featured image')
    stem = 'emas-pegadaian-' + today.strftime('%Y%m%d')
    return (stem + '-foto-dataloka',
            'Ilustrasi emas batangan untuk harga emas Antam dan UBS, ' + readable(today),
            'Ilustrasi emas batangan Dataloka.id; bukan foto produk aktual.',
            photo)


def upload_cover(wp, snapshot: dict, today: date, previous=None) -> int:
    """Idempotently upload the date's approved photo; fail if absent."""
    from dataloka_gold_image import photo_bytes
    media_slug, alt, description, photo = cover_spec(today)
    existing = wp.call('GET', 'media', {'slug': media_slug,
                                      'context': 'edit', 'per_page': 4})
    if len(existing) > 1:
        raise RuntimeError('Duplikat media emas; periksa manual')
    if existing:
        if existing[0].get('alt_text') != alt:
            raise RuntimeError('Media dengan slug sama bukan milik bot; batal terbit')
        return int(existing[0]['id'])
    image = photo_bytes(photo)
    filename = media_slug + '.jpg'
    req = urllib.request.Request(
        'https://dataloka.id/wp-json/wp/v2/media', data=image, method='POST',
        headers={'Authorization': wp.auth, 'Accept': 'application/json',
                 'Content-Type': 'image/jpeg',
                 'Content-Disposition': 'attachment; filename="' + filename + '"',
                 'User-Agent': 'DatalokaGoldNews/2.0'})
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            uploaded = json.loads(response.read(1_000_000).decode('utf-8'))
    except urllib.error.HTTPError as exc:
        raise RuntimeError('WordPress menolak featured image: HTTP ' + str(exc.code)) from None
    media_id = int(uploaded['id'])
    confirmed = wp.call('POST', f'media/{media_id}', payload={
        'alt_text': alt,
        'title': 'Harga Emas Antam dan UBS di Pegadaian - ' + readable(today),
        'caption': cover_caption(snapshot, today, previous),
        'description': description,
    })
    if confirmed.get('alt_text') != alt:
        raise RuntimeError('Alt text featured image tidak dapat diverifikasi')
    return media_id


def ensure_featured_tag(wp) -> int:
    """Require Featured term, creating it only if missing.

    Fails closed when WP does not grant taxonomy creation permission, so a
    published article is never mistakenly missing its requested tag.
    """
    found = wp.call('GET', 'tags', {'slug': 'featured', 'per_page': 5})
    matched = [item for item in found if item.get('slug') == 'featured']
    if len(matched) > 1:
        raise RuntimeError('Duplikat tag Featured di WordPress')
    if matched:
        return int(matched[0]['id'])
    try:
        term = wp.call('POST', 'tags', payload={'name': 'Featured',
                                               'slug': 'featured'})
    except RuntimeError as exc:
        # Another actor may have created it concurrently. Check read-only.
        found = wp.call('GET', 'tags', {'slug': 'featured', 'per_page': 5})
        matched = [item for item in found if item.get('slug') == 'featured']
        if len(matched) == 1:
            return int(matched[0]['id'])
        raise RuntimeError('Tag Featured belum tersedia dan tidak dapat dibuat; '
                           'artikel tidak diterbitkan') from exc
    if term.get('slug') != 'featured' or not int(term.get('id') or 0):
        raise RuntimeError('WordPress tidak mengonfirmasi tag Featured')
    return int(term['id'])


class GoldWPClient(_WPClient):
    """Gold-only bounded retries for idempotent WordPress GET requests.

    POSTs are never automatically retried. An ambiguous POST is reconciled by
    the deterministic slug on the next scheduled check.
    """
    def call(self, method, route, params=None, payload=None):
        if method != 'GET':
            return super().call(method, route, params=params, payload=payload)
        url = 'https://dataloka.id/wp-json/wp/v2/' + route
        if params:
            url += '?' + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, method='GET', headers={
            'Authorization': self.auth,
            'Accept': 'application/json',
            'User-Agent': 'DatalokaGoldNews/2.0',
        })
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(req, timeout=20) as response:
                    raw = response.read(2_000_000)
                    if len(raw) >= 2_000_000:
                        raise RuntimeError('WordPress returned an oversized response')
                    return json.loads(raw.decode('utf-8'))
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 502, 503, 504, 522) or attempt == 3:
                    raise RuntimeError(f'WordPress HTTP {exc.code} for GET {route}') from None
                wait = retry_after_seconds(exc, min(2 ** (attempt - 1), 10))
                if wait > 30:
                    raise RuntimeError(f'WordPress HTTP {exc.code}; Retry-After={wait}s, defer to next scheduled check') from None
                print(f'WordPress HTTP {exc.code}; retry safe GET in {wait}s', flush=True)
                time.sleep(wait)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt == 3:
                    raise RuntimeError('WordPress connection timeout/unavailable') from None
                wait = min(2 ** (attempt - 1), 10)
                print(f'WordPress GET unavailable; retry in {wait}s', flush=True)
                time.sleep(wait)
        raise RuntimeError('WordPress GET retry limit exhausted')


def publish(request: dict, snapshot: dict, today: date, previous=None):
    """Publish one verified post; return WordPress evidence for the ledger."""
    from dataloka_editorial_publisher import (validate_request,
                                              publish_one, verify_draft)
    req = validate_request(request, request['request_id'] + '.json')
    wp = GoldWPClient(os.environ.get('DATALOKA_WP_USERNAME'),
                      os.environ.get('DATALOKA_WP_APP_PASSWORD'))
    try:
        existing = wp.find_slug(req['slug'])
        if len(existing) > 1:
            raise RuntimeError('Slug WordPress tidak unik')
        if existing:
            post = wp.get_post(existing[0]['id'])
            if post.get('status') == 'publish':
                raw = (post.get('content') or {}).get('raw', '')
                marker_prefix = '<!-- dataloka-editorial:' + req['request_id'] + ':'
                if marker_prefix not in raw:
                    return {'status': 'EDITORIAL_PROTECTED', 'post_id': int(post['id']),
                            'slug': req['slug'], 'permalink': post.get('link'),
                            'featured_media_id': int(post.get('featured_media') or 0) or None}
                if int(post.get('featured_media') or 0) < 1:
                    raise RuntimeError('Artikel sudah terbit tetapi featured image kosong')
                try:
                    verify_draft(post, req)
                    yoast_ok = True
                except RuntimeError:
                    return {'status': 'EDITORIAL_PROTECTED', 'post_id': int(post['id']),
                            'slug': req['slug'], 'permalink': post.get('link'),
                            'featured_media_id': int(post.get('featured_media') or 0) or None}
                print(f"Sudah terbit: post {post['id']}; tidak membuat duplikat")
                return {'status': 'ALREADY_PUBLISHED', 'post_id': int(post['id']),
                        'slug': req['slug'], 'permalink': post.get('link'),
                        'featured_media_id': int(post.get('featured_media') or 0),
                        'yoast_verified': yoast_ok}
            verify_draft(post, req)
        featured_tag_id = ensure_featured_tag(wp)
        media_id = upload_cover(wp, snapshot, today, previous)
        enriched = validate_request(dict(request, featured_media_id=media_id),
                                    request['request_id'] + '.json')
        if existing:
            post = wp.get_post(existing[0]['id'])
            verify_draft(post, enriched)
            current_media = int(post.get('featured_media') or 0)
            if current_media not in (0, media_id):
                raise RuntimeError('Featured image edited by human; batal terbit')
            if current_media == 0:
                wp.call('POST', 'posts/' + str(post['id']),
                        payload={'featured_media': media_id})
        post_id = publish_one(wp, enriched)
        final = wp.find_slug(enriched['slug'])
        if len(final) != 1 or int(final[0].get('featured_media') or 0) != media_id:
            raise RuntimeError('Published article did not retain required featured image')
        verified = wp.get_post(final[0]['id'])
        if featured_tag_id not in verified.get('tags', []):
            raise RuntimeError('Published article is missing Featured tag')
        verify_draft(verified, enriched)
        return {'status': 'PUBLISHED', 'post_id': int(post_id),
                'slug': enriched['slug'], 'permalink': verified.get('link'),
                'featured_media_id': media_id, 'yoast_verified': True}
    except urllib.error.URLError as exc:
        raise RuntimeError('WordPress connection timeout/unavailable') from exc


def get_html() -> str:
    req = urllib.request.Request(SOURCE, headers={
        'User-Agent': 'DatalokaGoldNews/1.0 (editorial price verification)',
        'Accept': 'text/html', 'Accept-Language': 'id-ID,id;q=0.9',
        'Cache-Control': 'no-cache',
    })
    with urllib.request.urlopen(req, timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status} pada sumber')
        data = response.read(2_000_000)
        if len(data) >= 2_000_000:
            raise ValueError('HTML terlalu besar; cek sumber')
        return data.decode('utf-8')


def retry_after_seconds(exc, fallback: int) -> int:
    headers = getattr(exc, 'headers', None)
    raw = headers.get('Retry-After') if headers else None
    if not raw:
        return fallback
    try:
        seconds = int(raw.strip())
    except (ValueError, AttributeError):
        try:
            when = email.utils.parsedate_to_datetime(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            seconds = int((when - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return fallback
    return max(0, seconds)


def fetch_verified_snapshot(today: date, attempts: int = 3, delay: int = 2) -> dict:
    """Retry only safe source GETs and stale-date checks; never contact WordPress here."""
    for attempt in range(1, attempts + 1):
        try:
            return checked_snapshot(parse_html(get_html()), today)
        except SourceDateNotReady as exc:
            if attempt == attempts:
                raise
            wait = min(delay * (2 ** (attempt - 1)), 10)
            print(f'SOURCE_NOT_READY ({attempt}/{attempts}): {exc}; retry in {wait}s', flush=True)
            time.sleep(wait)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 502, 503, 504, 522) or attempt == attempts:
                raise
            wait = retry_after_seconds(exc, min(2 ** (attempt - 1), 10))
            if wait > 30:
                print(f'SOURCE_UNAVAILABLE: Retry-After={wait}s; defer to next scheduled check', flush=True)
                raise
            print(f'SOURCE_UNAVAILABLE HTTP {exc.code}; retry in {wait}s', flush=True)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt == attempts:
                raise
            wait = min(2 ** (attempt - 1), 10)
            print(f'SOURCE_UNAVAILABLE ({attempt}/{attempts}): {type(exc).__name__}; retry in {wait}s', flush=True)
            time.sleep(wait)
    raise RuntimeError('No source verification attempt')


def write_history(path: Path, history: dict):
    if os.environ.get("MANUAL_STATE_REQUIRED") == "1":
        from private_state import write_gold_history
        write_gold_history(history)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(history, ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    os.replace(temporary, path)


def emit_status(day: date, record: dict, detail: str = ''):
    status = record.get('status', 'FAILED')
    timestamp = record.get('last_checked_at', '')
    print(f"GOLD_STATUS={status} date={day.isoformat()} "
          f"attempt={record.get('attempt_count', 0)} at={timestamp}", flush=True)
    if detail:
        print('Detail: ' + detail, flush=True)
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as stream:
            stream.write(f"### Harga emas: {status}\n\n")
            stream.write(f"- Tanggal WIB: {day.isoformat()}\n")
            stream.write(f"- Pemeriksaan: {record.get('attempt_count', 0)}\n")
            stream.write(f"- Terakhir dicek: {timestamp}\n")
            if record.get('post_id'):
                stream.write(f"- Post ID: {record['post_id']}\n")
            if detail:
                stream.write('- Detail: ' + detail.replace('\n', ' ') + '\n')
    output = os.environ.get('GITHUB_OUTPUT')
    if output:
        with open(output, 'a', encoding='utf-8') as stream:
            stream.write(f"status={status}\n")
            stream.write(f"attempt_count={record.get('attempt_count', 0)}\n")
            if record.get('post_id'):
                stream.write(f"post_id={record['post_id']}\n")


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument('--publish', action='store_true',
                     help='Post ke Dataloka; wajib GOLD_PUBLISH_ENABLED=true')
    arg.add_argument('--snapshot-html', help='Snapshot lokal untuk pengujian')
    arg.add_argument('--today', help='Hanya untuk pengujian; tidak boleh dipakai dengan --publish')
    arg.add_argument('--history', type=Path, default=HISTORY)
    arg.add_argument('--output-request', type=Path, help='JSON artikel untuk pratinjau')
    arg.add_argument('--merge-history', nargs=2, metavar=('REMOTE', 'LOCAL'),
                     help='Rekonsiliasi dua salinan ledger tanpa menghapus riwayat')
    args = arg.parse_args()
    if args.merge_history:
        remote = json.loads(Path(args.merge_history[0]).read_text(encoding='utf-8'))
        local = json.loads(Path(args.merge_history[1]).read_text(encoding='utf-8'))
        write_history(args.history, merge_history(remote, local))
        print('LEDGER_MERGED: tanggal dan state terpelihara')
        return
    if args.publish and (args.today or args.snapshot_html):
        raise ValueError('Publikasi dilarang menggunakan tanggal/snapshot simulasi')
    if args.publish and (os.environ.get('GOLD_PUBLISH_ENABLED', '').lower() != 'true' or
                         os.environ.get('GOLD_TEMPLATE_V2_READY', '').lower() != 'true'):
        raise ValueError('Publikasi belum diaktifkan via GOLD_PUBLISH_ENABLED=true')

    now = datetime.now(ZoneInfo('Asia/Jakarta'))
    today = date.fromisoformat(args.today) if args.today else now.date()
    history = read_history(args.history)
    ledger = history.setdefault('publication_ledger', {})
    record = ledger.setdefault(today.isoformat(), {})
    record['last_checked_at'] = now.isoformat(timespec='seconds')
    record['attempt_count'] = int(record.get('attempt_count', 0)) + 1

    if args.publish and should_skip_remote(history, today):
        status = record.get('status') if record.get('status') in (
            'EDITORIAL_PROTECTED', 'LEDGER_RECONCILED') else 'ALREADY_PUBLISHED'
        record['status'] = status
        record['publication_date'] = today.isoformat()
        record['verified_at'] = record.get('verified_at') or now.isoformat(timespec='seconds')
        emit_status(today, record, 'Ledger terminal; sumber dan WordPress tidak diakses.')
        write_history(args.history, history)
        return

    request_id, slug = deterministic_identity(today)
    try:
        if args.publish and record.get('status') in (
                'PUBLISHING', 'WORDPRESS_TEMPORARY_ERROR'):
            wp = GoldWPClient(os.environ.get('DATALOKA_WP_USERNAME'),
                              os.environ.get('DATALOKA_WP_APP_PASSWORD'))
            matches = wp.find_slug(slug)
            if len(matches) > 1:
                raise RuntimeError('Beberapa artikel memiliki slug harian yang sama')
            if matches:
                post = wp.get_post(matches[0]['id'])
                recovered = reconcile_post(post, request_id)
                if recovered in ('LEDGER_RECONCILED', 'EDITORIAL_PROTECTED'):
                    record.update({'status': recovered, 'post_id': int(post['id']),
                                   'slug': slug, 'permalink': post.get('link'),
                                   'featured_media_id': int(post.get('featured_media') or 0) or None,
                                   'publication_date': today.isoformat(),
                                   'verified_at': now.isoformat(timespec='seconds')})
                    history.setdefault('published_dates', [])
                    if today.isoformat() not in history['published_dates']:
                        history['published_dates'].append(today.isoformat())
                    emit_status(today, record, 'Post WordPress direkonsiliasi; tidak ada publikasi ulang.')
                    write_history(args.history, history)
                    return

        if args.snapshot_html:
            raw = Path(args.snapshot_html).read_text(encoding='utf-8')
            snapshot = checked_snapshot(parse_html(raw), today)
        else:
            snapshot = fetch_verified_snapshot(today)
        record.update({'status': 'SOURCE_VALIDATED',
                       'price_date': today.isoformat(),
                       'data_fingerprint': fingerprint(snapshot),
                       'prices': {'ANTAM': snapshot['ANTAM'], 'UBS': snapshot['UBS']}})
        history.setdefault('dates', {})
        if today.isoformat() not in history['dates']:
            history['dates'][today.isoformat()] = snapshot
        elif history['dates'][today.isoformat()] != snapshot:
            raise ValueError('Koreksi data pada tanggal yang sama perlu verifikasi editorial; riwayat lama dipertahankan')
        previous = find_previous(history, today)
        observed_at = datetime.now(ZoneInfo('Asia/Jakarta')) if not args.snapshot_html else None
        request = make_request(snapshot, today, previous, observed_at=observed_at)
        record['slug'] = request['slug']
        record['request_id'] = request['request_id']
        if args.output_request:
            args.output_request.parent.mkdir(parents=True, exist_ok=True)
            args.output_request.write_text(json.dumps(request, ensure_ascii=False, indent=2) + '\n',
                                           encoding='utf-8')
        if args.publish:
            record['status'] = 'PUBLISHING'
            record['publication_date'] = today.isoformat()
            record['publish_attempt_count'] = int(record.get('publish_attempt_count', 0)) + 1
            write_history(args.history, history)
            evidence = publish(request, snapshot, today, previous)
            record.update(evidence)
            record['publication_date'] = today.isoformat()
            record['status'] = evidence.get('status', 'PUBLISHED')
            record['data_fingerprint'] = fingerprint(snapshot)
            record['prices'] = {'ANTAM': snapshot['ANTAM'], 'UBS': snapshot['UBS']}
            record['verified_at'] = datetime.now(ZoneInfo('Asia/Jakarta')).isoformat(timespec='seconds')
            history.setdefault('published_dates', [])
            if today.isoformat() not in history['published_dates']:
                history['published_dates'].append(today.isoformat())
            print('OK: ' + today.isoformat() + ' / ' + request['title'])
        else:
            record['status'] = 'SOURCE_VALIDATED'
            print('DRY RUN: data resmi hari ini lolos, WordPress tidak disentuh')
    except Exception as exc:
        record['status'] = classify_failure(exc)
        record['last_error'] = f'{type(exc).__name__}: {exc}'[:500]
        emit_status(today, record, record['last_error'])
        write_history(args.history, history)
        raise
    record['last_checked_at'] = datetime.now(ZoneInfo('Asia/Jakarta')).isoformat(timespec='seconds')
    record.pop('last_error', None)
    emit_status(today, record)
    write_history(args.history, history)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'GAGAL AMAN: {type(exc).__name__}: {exc}', file=sys.stderr)
        raise SystemExit(1)
