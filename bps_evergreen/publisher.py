"""Dataloka BPS pilot. Draft only; never publish or update existing posts."""
import argparse
import html
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from io import BytesIO
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo
import requests

BPS = "https://webapi.bps.go.id/v1/api"
WP = "https://dataloka.id/wp-json/wp/v2"
OUT = Path("bps-output")
# IDs are candidates from official table URLs, NOT verified live API IDs.
# Only an exact metadata match, annual slice and all 38 provinces permit drafting.
# Candidate tables checked against BPS's published 2025 provincial tables.
# WebAPI metadata and every province cell still have to pass draft validation.
CURATED_SOCIAL = [
    {"id": 845, "label": "Persentase Rumah Tangga yang Memiliki Akses terhadap Sumber Air Minum Layak Menurut Provinsi",
     "name": "Persentase Rumah Tangga dengan Akses Air Minum Layak", "slug": "akses-air-minum-layak-menurut-provinsi",
     "source": "https://www.bps.go.id/assets/statistics-table/2/ODQ1IzI%3D/persentase-rumah-tangga-yang-memiliki-akses-terhadap-sumber-air-minum-layak-menurut-provinsi.html",
     "unit": "persen", "allowed_units": ["persen", "percent", "%"], "max": 100, "min_year": 2025, "tags": ["bps", "air minum", "susenas"]},
    {"id": 847, "label": "Persentase Rumah Tangga menurut Provinsi dan Memiliki Akses terhadap Sanitasi Layak",
     "name": "Persentase Rumah Tangga dengan Akses Sanitasi Layak", "slug": "akses-sanitasi-layak-menurut-provinsi",
     "source": "https://www.bps.go.id/id/statistics-table/2/ODQ3IzI%3D/persentase-rumah-tangga-menurut-provinsi-dan-memiliki-akses-terhadap-sanitasi-layak--persen-.html",
     "unit": "persen", "allowed_units": ["persen", "percent", "%"], "max": 100, "min_year": 2025, "tags": ["bps", "sanitasi", "susenas"]},
    {"id": 1241, "label": "11.1.1.(a) Persentase Rumah Tangga yang Memiliki Akses Terhadap Hunian Yang Layak Menurut Provinsi",
     "name": "Persentase Rumah Tangga dengan Akses Hunian Layak", "slug": "akses-hunian-layak-menurut-provinsi",
     "source": "https://www.bps.go.id/id/statistics-table/2/MTI0MSMy/11-1-1-a-persentase-rumah-tangga-yang-memiliki-akses-terhadap-hunian-yang-layak-menurut-provinsi.html",
     "unit": "persen", "allowed_units": ["persen", "percent", "%"], "max": 100, "min_year": 2025, "tags": ["bps", "perumahan", "susenas"]},
]
CATALOG = [
    # Official BPS table candidates. Exact API metadata and 38 numeric rows are still required.
    {"id":491,"label":"Produksi Telur Ayam Petelur menurut Provinsi","name":"Produksi Telur Ayam Petelur","slug":"produksi-telur-ayam-petelur-provinsi","source":"https://www.bps.go.id/id/statistics-table/2/NDkxIzI%3D/produksi-telur-ayam-petelur-menurut-provinsi-ton.html","unit":"ton","allowed_units":["ton","tons","ton/tons","ton (tons)"],"region_dimension":["provinsi","province","38 provinsi","wilayah","provinsi/kabupaten/kota/indonesia"],"max":100000000,"min_year":2025,"tags":["bps","peternakan","telur"]},
    {"id": 494, "retired": True, "label": "[Metode Baru] Indeks Pembangunan Manusia (IPM) menurut Provinsi",
     "name": "Indeks Pembangunan Manusia (IPM)", "slug": "provinsi-ipm-tertinggi",
     "source": "https://www.bps.go.id/id/statistics-table/2/NDk0IzI%3D/rata-rata-lama-sekolah-menurut-provinsi.html",
     "unit": "poin", "allowed_units": ["", "-", "indeks", "index", "poin", "point", "points", "indeks/index", "indeks (index)", "tanpa satuan", "dimensionless"], "max": 100},
    {"id": 1429, "label": "Rata-Rata Lama Sekolah Penduduk Umur 15 Tahun ke Atas Menurut Provinsi",
     "name": "Rata-rata Lama Sekolah Penduduk Umur 15 Tahun ke Atas", "slug": "provinsi-rata-rata-lama-sekolah-tertinggi",
     "source": "https://www.bps.go.id/id/statistics-table/2/MTQyOSMy/penerimaan-daerah-menurut-sumber.html",
     "unit": "tahun", "allowed_units": ["tahun", "year", "years", "tahun/year", "tahun/years", "tahun (year)", "tahun (years)"], "max": 40},
    # Candidate from BPS AllStats listing; verify exact API metadata before drafting.
    {"id": 2207, "label": "[Metode Baru] Indeks Pembangunan Manusia (IPM) menurut Provinsi (Umur Harapan Hidup Hasil Long Form SP2020)",
     "name": "Indeks Pembangunan Manusia (IPM)", "slug": "provinsi-ipm-tertinggi",
     "source": "https://www.bps.go.id/id/statistics-table/2/MjIwNyMy/metode-baru-indeks-pembangunan-manusia-ipm-menurut-provinsi-umur-harapan-hidup-hasil-long-form-sp2020.html",
     "min_year": 2026, "unit": "poin", "allowed_units": ["", "-", "indeks", "index", "poin", "point", "points", "indeks/index", "indeks (index)", "tanpa satuan", "dimensionless"], "max": 100},
    # Separate poverty and inequality series: explicit combined-area March slice.
    # The live BPS metadata and all 38 cells are checked before a draft is allowed.
    {"id": 192, "label": "Persentase Penduduk Miskin (P0) Menurut Provinsi dan Daerah",
     "name": "Persentase Penduduk Miskin", "slug": "persentase-penduduk-miskin-maret-provinsi",
     "source": "https://www.bps.go.id/id/statistics-table/2/MTkyIzI%3D/persentase-penduduk-miskin--p0--menurut-provinsi-dan-daerah.html",
     "unit": "persen", "allowed_units": ["persen", "percent", "%"], "max": 100,
     "region_dimension": ["38 provinsi", "provinsi"], "subvariable": "Jumlah",
     "subperiod": "Semester 1 (Maret)", "period_name": "Maret", "tags": ["bps", "kemiskinan"]},
    {"id": 98, "label": "Gini Ratio Menurut Provinsi dan Daerah",
     "name": "Rasio Gini", "slug": "rasio-gini-maret-provinsi",
     "source": "https://www.bps.go.id/id/statistics-table/2/OTgjMg%3D%3D/gini-rasio",
     "unit": "poin", "allowed_units": ["", "-", "indeks", "index", "poin", "point", "points"], "max": 1,
     "region_dimension": ["38 provinsi", "provinsi"], "subvariable": "Perkotaan+Perdesaan",
     "subperiod": "Semester 1 (Maret)", "period_name": "Maret", "tags": ["bps", "ketimpangan"]},
    {"id": 2206, "label": "[Metode Baru] Umur Harapan Hidup Saat Lahir (UHH) Hasil Long Form SP2020",
     "name": "Umur Harapan Hidup Saat Lahir", "slug": "umur-harapan-hidup-provinsi",
     "source": "https://www.bps.go.id/id/statistics-table/2/MjIwNiMy/-metode-baru--umur-harapan-hidup-saat-lahir--uhh--hasil-long-form-sp2020.html",
     "unit": "tahun", "allowed_units": ["", "tahun", "year", "years", "tahun/year", "tahun/years", "tahun (year)"], "max": 120,
     "cover_asset": "assets/uhh-dataloka-2026.png", "cover": True,
     "region_dimension": ["provinsi/kabupaten/kota/indonesia", "wilayah", "provinsi"]},
]
# Standard provincial BPS codes; no national aggregate or regional totals.
PROVINCES = dict(zip(
    "1100 1200 1300 1400 1500 1600 1700 1800 1900 2100 3100 3200 3300 3400 3500 3600 5100 5200 5300 6100 6200 6300 6400 6500 7100 7200 7300 7400 7500 7600 8100 8200 9100 9200 9400 9500 9600 9700".split(),
    ["Aceh","Sumatera Utara","Sumatera Barat","Riau","Jambi","Sumatera Selatan","Bengkulu","Lampung","Kepulauan Bangka Belitung","Kepulauan Riau","DKI Jakarta","Jawa Barat","Jawa Tengah","DI Yogyakarta","Jawa Timur","Banten","Bali","Nusa Tenggara Barat","Nusa Tenggara Timur","Kalimantan Barat","Kalimantan Tengah","Kalimantan Selatan","Kalimantan Timur","Kalimantan Utara","Sulawesi Utara","Sulawesi Tengah","Sulawesi Selatan","Sulawesi Tenggara","Gorontalo","Sulawesi Barat","Maluku","Maluku Utara","Papua Barat","Papua Barat Daya","Papua","Papua Selatan","Papua Tengah","Papua Pegunungan"]
))
# Codes alone cannot establish names: validate against API labels by set, not map.
EXPECTED_NAMES = set(PROVINCES.values())
def norm(s):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(s))).casefold().split())

def clean(s):
    return " ".join(re.sub(r"<[^>]*>", " ", html.unescape(str(s))).split())

def esc(s): return html.escape(str(s))
def fmt(n): return f"{n:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")

def get_bps(path, params=None):
    key = os.environ.get("BPS_API_KEY", "")
    if not key:
        raise ValueError("BPS_API_KEY belum disetel")
    url = BPS + "/" + path.strip("/") + "/key/" + quote(key, safe="")
    # Do not log URLs or exceptions that may contain the key.
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=(10, 60), allow_redirects=False)
            if r.status_code in (429, 500, 502, 503, 504, 522):
                if attempt < 2:
                    delay = r.headers.get("Retry-After", "")
                    time.sleep(min(60, max(2 ** attempt, int(delay) if delay.isdigit() else 0)))
                    continue
            if r.status_code != 200:
                raise ValueError(f"BPS HTTP {r.status_code}")
            try:
                j = r.json()
            except requests.exceptions.JSONDecodeError:
                raise ValueError("Respons BPS JSON tidak valid") from None
            if not isinstance(j, dict):
                raise ValueError("Respons BPS JSON tidak valid")
            if j.get("status") != "OK" or j.get("data-availability") != "available":
                raise ValueError("Respons BPS tidak tersedia atau gagal")
            return j
        except requests.RequestException:
            if attempt == 2:
                raise ValueError("Koneksi BPS gagal") from None
            time.sleep(2 ** attempt)
    raise ValueError("BPS gagal setelah retry")

def available_periods(var_id):
    # The period ID is not the calendar year; discover it from BPS metadata.
    path = f"list/model/th/domain/0000/var/{var_id}"
    periods = {}
    total_pages = None
    for page in range(1, 31):
        j = get_bps(path, {"lang": "ind", "page": page})
        meta, items = j["data"]
        if int(meta["page"]) != page or not isinstance(items, list):
            raise ValueError("Metadata periode BPS tidak valid")
        pages = int(meta["pages"])
        if pages < 1 or pages > 30 or (total_pages is not None and pages != total_pages):
            raise ValueError("Metadata pagination periode BPS tidak valid atau melebihi batas")
        total_pages = pages
        for item in items:
            label = str(item["th"])
            period_id = str(item["th_id"])
            if not re.fullmatch(r"20\d\d", label) or not period_id.isdigit():
                continue
            year = int(label)
            if year > datetime.now(ZoneInfo("Asia/Jakarta")).year:
                continue
            if year in periods and periods[year] != period_id:
                raise ValueError("Metadata periode BPS ambigu")
            periods[year] = period_id
        if page == pages:
            break
    if not periods:
        raise ValueError("Metadata periode tahunan BPS tidak tersedia")
    return sorted(periods.items(), reverse=True)

def editorial_periods(periods, min_year=0, historical=False, current_year=None):
    current_year = current_year or datetime.now(ZoneInfo("Asia/Jakarta")).year
    eligible = sorted(((year, ident) for year, ident in periods if year <= current_year), reverse=True)
    if not eligible:
        raise ValueError("Data periode tidak tersedia")
    if eligible[0][0] < min_year:
        raise ValueError("Data lebih lama dari rilis resmi yang sudah diketahui")
    if historical:
        return eligible
    floor = max(min_year, current_year - 2)
    candidates = [(year, ident) for year, ident in eligible if year >= floor]
    if not candidates:
        raise ValueError("Data lebih lama dari batas editorial")
    return candidates

def latest_period(var_id):
    return editorial_periods(available_periods(var_id))[0]

def fetch_annual_data(cfg):
    year, period_id = editorial_periods(available_periods(cfg["id"]), cfg.get("min_year", 0))[0]
    j = get_bps(f"list/model/data/domain/0000/var/{cfg['id']}/th/{period_id}", {"lang": "ind"})
    years = j.get("tahun", [])
    if len(years) != 1 or str(years[0]["val"]) != period_id or str(years[0]["label"]) != str(year):
        raise ValueError("Metadata periode respons tidak sesuai permintaan")
    return j

def fetch_history(cfg):
    periods = editorial_periods(available_periods(cfg["id"]), cfg.get("min_year", 0), historical=True)[:3]
    for year, period_id in periods:
        j = get_bps(f"list/model/data/domain/0000/var/{cfg['id']}/th/{period_id}", {"lang": "ind"})
        years = j.get("tahun", [])
        if len(years) != 1 or str(years[0]["val"]) != period_id or str(years[0]["label"]) != str(year):
            raise ValueError("Metadata periode respons tidak sesuai permintaan")
        yield j

def unit_normalize(value):
    unit = norm(value if value is not None else "")
    unit = re.sub(r"\s*/\s*", "/", unit)
    if unit.startswith("(") and unit.endswith(")"):
        unit = unit[1:-1].strip()
    return unit

def metadata_diagnostics(j, cfg):
    # Emit only selected metadata, never URLs, request headers, full payloads or secrets.
    key = os.environ.get("BPS_API_KEY", "")
    def safe(v):
        s = clean(v)
        if key:
            s = s.replace(key, "[REDACTED]").replace(quote(key, safe=""), "[REDACTED]")
        return s[:180]
    def labels(field, limit=45):
        items = j.get(field, [])
        return [{"id":safe(x.get("val")), "label":safe(x.get("label"))} for x in items[:limit] if isinstance(x,dict)]
    return {"indicator":cfg["id"], "variables":[{"id":safe(x.get("val")), "label":safe(x.get("label")), "unit":safe(x.get("unit")), "unit_present":"unit" in x} for x in j.get("var",[])[:10]],
            "region_dimension":safe(j.get("labelvervar")), "regions_count":len(j.get("vervar",[])),
            "province_regions":[{"id":safe(x.get("val")), "label":safe(x.get("label"))} for x in j.get("vervar",[]) if str(x.get("val")) in PROVINCES],
            "subvariables":labels("turvar"), "periods":labels("tahun"), "subperiods":labels("turtahun"),
            "data_cells":len(j.get("datacontent",{}))}

def annual_rank(j, cfg):
    var = j["var"]
    if len(var) != 1 or str(var[0]["val"]) != str(cfg["id"]) or norm(var[0]["label"]) != norm(cfg["label"]):
        raise ValueError("ID/judul indikator tidak cocok")
    # BPS returned JSON null for both exact-match verified tables. Their official
    # table definitions establish points (IPM) and years (RLS 15+).
    observed_unit = var[0].get("unit")
    known_null = "unit" in var[0] and observed_unit is None and cfg["id"] in (494, 1429, 2207)
    if not known_null and unit_normalize(observed_unit) not in cfg["allowed_units"]:
        raise ValueError("Satuan tidak cocok")
    if norm(j["labelvervar"]) not in cfg.get("region_dimension", ("provinsi", "province", "38 provinsi")):
        raise ValueError("Dimensi wilayah bukan provinsi")
    def select_dimension(items, label, default_labels):
        if label:
            matched = [item for item in items if norm(item["label"]) == norm(label)]
            if len(matched) != 1:
                raise ValueError("Dimensi turunan tidak cocok dengan pilihan editorial")
            return matched[0]
        if len(items) != 1 or (default_labels and norm(items[0]["label"]) not in default_labels):
            raise ValueError("Dimensi turunan ambigu; perlu pemetaan editor")
        return items[0]
    subvar = select_dimension(j["turvar"], cfg.get("subvariable"), ())
    tp = select_dimension(j["turtahun"], cfg.get("subperiod"), ("tahun", "year", "tahunan"))
    regions = [x for x in j["vervar"] if str(x["val"]) in PROVINCES]
    aliases = {norm("DKI Jakarta"): "DKI Jakarta", norm("DK Jakarta"): "DKI Jakarta",
               norm("D.I. Yogyakarta"): "DI Yogyakarta", norm("DI Yogyakarta"): "DI Yogyakarta",
               norm("D I Yogyakarta"): "DI Yogyakarta",
               norm("Kep. Bangka Belitung"): "Kepulauan Bangka Belitung",
               norm("Kep. Riau"): "Kepulauan Riau"}
    names = {norm(x): x for x in EXPECTED_NAMES}
    names.update(aliases)
    pairs = [(str(x["val"]), names.get(norm(x["label"]))) for x in regions]
    if len(pairs) != 38 or {name for _, name in pairs} != EXPECTED_NAMES or len({code for code, _ in pairs}) != 38 or any(PROVINCES[code] != name for code, name in pairs):
        raise ValueError("Cakupan 38 provinsi belum lengkap atau nama tidak cocok")
    years = [x for x in j["tahun"] if re.fullmatch(r"20\d\d", str(x["label"]))]
    if not years:
        raise ValueError("Metadata tahun tidak tersedia")
    year = max(years, key=lambda x: int(x["label"]))
    yr = str(year["label"])
    if int(yr) > datetime.now(ZoneInfo("Asia/Jakarta")).year:
        raise ValueError("Tahun data melebihi tahun berjalan")
    rows = []
    for code, name in pairs:
        k = code + str(var[0]["val"]) + str(subvar["val"]) + str(year["val"]) + str(tp["val"])
        raw = j["datacontent"].get(k)
        try:
            if isinstance(raw, bool) or raw is None:
                raise InvalidOperation
            value = Decimal(str(raw))
            if not value.is_finite() or not 0 <= value <= cfg["max"]:
                raise InvalidOperation
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("Data terbaru tidak lengkap atau di luar rentang") from None
        rows.append((name, value))
    rows.sort(key=lambda x: (-x[1], x[0]))
    return yr, rows, clean(var[0].get("note") or ""), clean(var[0].get("def") or "")

def build_article(j, cfg, history=None):
    yr, rows, note, definition = annual_rank(j, cfg)
    name, unit = cfg["name"], cfg["unit"]
    top, low = rows[0][1], rows[-1][1]
    top_names = ", ".join(n for n,v in rows if v == top)
    low_names = ", ".join(n for n,v in rows if v == low)
    short_name = "IPM" if cfg["id"] in (494,2207) else "Rata-rata Lama Sekolah Usia 15 Tahun ke Atas" if cfg["id"] == 1429 else cfg["name"]
    period_label = f"{cfg['period_name']} {yr}" if cfg.get("period_name") else yr
    title = f"Daftar {short_name} 38 Provinsi di Indonesia pada {period_label}, {top_names} Tertinggi"
    if len(title) > 100:
        title = f"Daftar {short_name} 38 Provinsi Indonesia pada {period_label}"
    if len(title) > 100:
        title = title[:99].rsplit(" ", 1)[0]
    slug = f"{cfg['slug']}-{yr}"
    lead = f"Berdasarkan data Badan Pusat Statistik (BPS), {top_names} berada di posisi teratas berdasarkan {name.lower()} pada {period_label}, dengan nilai {fmt(top)} {unit}."
    ranked = []
    previous = None
    rank = 0
    for i,(province,value) in enumerate(rows,1):
        if value != previous: rank = i
        bg = "#f2f7fc" if i % 2 == 0 else "#ffffff"
        weight = "700" if rank <= 3 else "500"
        cell = f"padding:12px 10px;border:0;border-bottom:1px solid #e2e8f0;background:{bg};color:#132856;line-height:1.45"
        ranked.append(
            f"<tr><td style='{cell};text-align:center;font-weight:{weight};font-variant-numeric:tabular-nums'>{rank}</td>"
            f"<th scope='row' style='{cell};text-align:left;font-weight:{weight};overflow-wrap:anywhere'>{esc(province)}</th>"
            f"<td style='{cell};text-align:right;font-weight:{weight};font-variant-numeric:tabular-nums;white-space:nowrap'>{fmt(value)}</td></tr>"
        )
        previous = value
    content = f"<p><strong>Dataloka.id</strong> - {esc(lead)}</p>"
    top_five = "; ".join(f"{n} ({fmt(v)} {unit})" for n,v in rows[:5])
    bottom_three = "; ".join(f"{n} ({fmt(v)} {unit})" for n,v in rows[-3:])
    content += f"<p>Lima provinsi dengan nilai tertinggi dalam data tersebut adalah {esc(top_five)}.</p>"
    content += f"<p>Di sisi lain, tiga provinsi pada bagian terbawah daftar adalah {esc(bottom_three)}. Selisih antara nilai tertinggi dan terendah mencapai {fmt(top-low)} {esc(unit)}.</p>"
    if history:
        series = [(int(y), {n:v for n,v in r}) for y,r in history]
        series.sort()
        if series[-1][0] != int(yr):
            raise ValueError("Data historis tidak mencapai periode terbaru")
        if len(series) > 1:
            previous_year, previous_rows = series[-2]
            if top_names in previous_rows:
                change = top - previous_rows[top_names]
                direction = "naik" if change > 0 else "turun" if change < 0 else "tidak berubah"
                content += f"<p>Dibandingkan {previous_year}, nilai {esc(top_names)} {direction} {fmt(abs(change))} {esc(unit)}. Perbandingan ini memakai indikator dan definisi yang sama dari seri BPS.</p>"
            content += f"<h2>Perkembangan {esc(name)} hingga {esc(period_label)}</h2>"
            content += "<p>Seri berikut memperlihatkan nilai provinsi dengan posisi tertinggi pada periode terbaru. Tahun yang tidak memiliki cakupan 38 provinsi yang sebanding tidak dicampurkan.</p>"
            content += "<ul>" + "".join(f"<li>{y}: {fmt(values[top_names])} {esc(unit)}</li>" for y,values in series if top_names in values) + "</ul>"
    if cfg["id"] == 2207:
        content += "<p>Data IPM ini menggunakan umur harapan hidup hasil Long Form Sensus Penduduk 2020 sebagai salah satu komponen penghitungan. Perbandingan dengan seri berbeda perlu memperhatikan metodologi BPS.</p>"
    elif cfg["id"] == 1429:
        content += "<p>Indikator ini merujuk pada penduduk berusia 15 tahun ke atas, sehingga berbeda cakupan dengan indikator rata-rata lama sekolah dalam penghitungan IPM.</p>"
    if definition:
        content += f"<p>Definisi indikator menurut metadata BPS: {esc(definition)}</p>"
    header = "padding:12px 10px;background:#132856;color:#ffffff;border:0;font-weight:700;font-size:13px;line-height:1.4"
    content += (
        f"<h2>Daftar {esc(name)} menurut Provinsi, {esc(period_label)}</h2>"
        "<div class='dataloka-data-table' style='width:100%;max-width:100%;box-sizing:border-box;margin:16px 0;border:1px solid #dce5ef;border-radius:14px;overflow:hidden;background:#ffffff;box-shadow:0 3px 12px rgba(19,40,86,.06)'>"
        f"<div style='padding:12px 14px;background:#e8f3ff;color:#132856;font-size:13px;font-weight:600'>DATA BPS &middot; {esc(period_label)} &middot; {len(rows)} provinsi</div>"
        "<div style='overflow-x:auto;-webkit-overflow-scrolling:touch'>"
        f"<table aria-label='Daftar {esc(name)} menurut provinsi, {esc(period_label)}' style='width:100%;min-width:280px;table-layout:fixed;border:0;border-collapse:collapse;margin:0;font-size:14px'>"
        f"<thead><tr><th scope='col' style='{header};width:24%;text-align:center'>Peringkat</th>"
        f"<th scope='col' style='{header};width:49%;text-align:left'>Provinsi</th>"
        f"<th scope='col' style='{header};width:27%;text-align:right;overflow-wrap:anywhere'>Nilai ({esc(unit)})</th></tr></thead>"
        f"<tbody>{''.join(ranked)}</tbody></table></div></div>"
    )
    if note: content += f"<p>Catatan data BPS: {esc(note)}</p>"
    content += f"<p>Sumber: Badan Pusat Statistik (BPS), periode {esc(period_label)}. Pengolahan: Dataloka.id.</p><p>{esc(cfg['source'])}</p>"
    return {"title":title, "slug":slug, "summary":lead[:300], "content_html":content,
            "seo":{"focus_keyphrase": f"{name.lower()} menurut provinsi", "seo_title":title,
                   "meta_description":lead[:157].rsplit(" ",1)[0]+"." if len(lead)>160 else lead},
            "source":cfg["source"], "period":yr, "indicator_id":cfg.get("id"), "status":"draft", "rows":[{"name":n,"value":str(v)} for n,v in rows], "short_name":short_name, "unit":unit, "tags":cfg.get("tags", ["bps", "kesehatan"] if cfg["id"] == 2206 else ["bps", "pendidikan"]), "cover":bool(cfg.get("cover") and yr == "2026"), "cover_asset":cfg.get("cover_asset") if yr == "2026" else None }


def official_bps_table_url(indicator_id, label):
    token = __import__("base64").b64encode((str(indicator_id) + "#2").encode("utf-8")).decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", norm(label)).strip("-")
    return "https://www.bps.go.id/id/statistics-table/2/" + quote(token, safe="") + "/" + slug + ".html"

# Discovery is deliberately conservative: random API pages, explicit editorial
# subjects, and unambiguous annual slices only. No guessed variable IDs or units.
def discover_candidates(seed=None):
    rng = random.Random(seed or datetime.now(ZoneInfo("Asia/Jakarta")).strftime("%Y-%m-%d"))
    path = "list/model/var/domain/0000"
    first = get_bps(path, {"lang":"ind","page":1})["data"]
    pages = int(first[0]["pages"])
    if int(first[0]["page"]) != 1 or not 1 <= pages <= 10000:
        raise ValueError("Metadata katalog BPS tidak valid")
    selected = rng.sample(range(1,pages+1), min(12,pages))
    known = {x["id"] for x in CATALOG + CURATED_SOCIAL}
    candidates = []
    seen = set()
    allowed = r"penduduk|kependudukan|demografi|pendidikan|sekolah|kesehatan|kemiskinan|ketimpangan|pengangguran|tenaga kerja|ketenagakerjaan|angkatan kerja|pekerja|upah|perumahan|sanitasi|air minum|internet|telekomunikasi|pertanian|perkebunan|peternakan|perikanan|transportasi|pariwisata|lingkungan|gender|pembangunan manusia|pdrb|produk domestik|pertumbuhan ekonomi|energi|listrik|industri|ekspor|impor"
    excluded = r"\b(kurs|emas|kripto|saham|obligasi|reksa dana|dividen|ipo|asuransi|pembiayaan|nasabah|emiten|laba|rugi|valuasi|startup|harga harian|harga komoditas|indeks harga)\b|proyeksi|target|simulasi|perkiraan|skenario"
    units = {"persen":("persen",100), "%":("persen",100), "percent":("persen",100),
             "orang":("orang",10**10), "jiwa":("jiwa",10**10), "tahun":("tahun",120),
             "unit":("unit",10**12), "hektar":("hektar",10**12), "ha":("hektar",10**12),
             "ton":("ton",10**15), "ribu ton":("ribu ton",10**12), "ribu orang":("ribu orang",10**9),
             "ribu jiwa":("ribu jiwa",10**9), "rupiah":("rupiah",10**18),
             "ribu rupiah":("ribu rupiah",10**15), "juta rupiah":("juta rupiah",10**12),
             "miliar rupiah":("miliar rupiah",10**12), "km":("km",10**10),
             "kilometer":("km",10**10), "poin":("poin",10**9)}
    for page in selected:
        meta, items = first if page == 1 else get_bps(path, {"lang":"ind","page":page})["data"]
        if int(meta["page"]) != page or int(meta["pages"]) != pages or not isinstance(items,list):
            continue
        for item in items:
            if not isinstance(item,dict) or not str(item.get("var_id","")).isdigit():
                continue
            ident = int(item["var_id"])
            label = clean(item.get("title",""))
            unit = unit_normalize(item.get("unit"))
            subject = clean(item.get("sub_name",""))
            if ident in known or ident in seen or not label or len(label)>150 or unit not in units:
                continue
            if not re.search(allowed,norm(label+" "+subject)) or re.search(excluded,norm(label+" "+subject)):
                continue
            name = re.sub(r"\s+menurut provinsi\s*$","",label,flags=re.I)
            if not name: continue
            slug = re.sub(r"[^a-z0-9]+","-",norm(name)).strip("-")[:110].strip("-")
            if not slug: continue
            display_unit, maximum = units[unit]
            tags = ["bps"]
            for pattern,tag in [(r"penduduk|demografi","kependudukan"),(r"sekolah|pendidikan","pendidikan"),(r"kesehatan","kesehatan"),(r"miskin|kemiskinan","kemiskinan"),(r"tenaga kerja|pengangguran|pekerja","ketenagakerjaan"),(r"pdrb|ekonomi","ekonomi")]:
                if re.search(pattern,norm(label+" "+subject)): tags.append(tag)
            candidates.append({"id":ident,"label":label,"name":name,"slug":f"bps-{slug}-{ident}",
                "source":official_bps_table_url(ident, label),"unit":display_unit,
                "allowed_units":[unit],"max":maximum,"tags":tags,"dynamic":True,
                "region_dimension":["provinsi","province","38 provinsi","wilayah","provinsi/kabupaten/kota/indonesia"]})
            seen.add(ident)
    rng.shuffle(candidates)
    return candidates[:24]

def national_value(j,cfg):
    var=j["var"]
    if len(var)!=1 or str(var[0]["val"])!=str(cfg["id"]) or norm(var[0]["label"])!=norm(cfg["label"]):
        raise ValueError("ID/judul indikator tidak cocok")
    if unit_normalize(var[0].get("unit")) not in cfg["allowed_units"]:
        raise ValueError("Satuan tidak cocok")
    if len(j["turvar"])!=1 or len(j["turtahun"])!=1 or norm(j["turtahun"][0]["label"]) not in ("tahun","year","tahunan"):
        raise ValueError("Dimensi historis ambigu")
    if len(j["tahun"])!=1 or not re.fullmatch(r"20\d\d",str(j["tahun"][0]["label"])):
        raise ValueError("Periode historis tidak valid")
    national=[r for r in j["vervar"] if norm(r["label"]) in ("indonesia","nasional")]
    if len(national)!=1:
        raise ValueError("Dimensi agregat nasional tidak tersedia")
    r=national[0]; y=j["tahun"][0]
    k=str(r["val"])+str(var[0]["val"])+str(j["turvar"][0]["val"])+str(y["val"])+str(j["turtahun"][0]["val"])
    raw=j["datacontent"].get(k)
    if isinstance(raw,bool) or raw is None: raise ValueError("Data nasional tidak lengkap")
    try: v=Decimal(str(raw))
    except (InvalidOperation,ValueError,TypeError): raise ValueError("Data nasional tidak valid") from None
    if not v.is_finite() or not 0<=v<=cfg["max"]: raise ValueError("Data nasional di luar rentang")
    return int(y["label"]),v

def dynamic_article(cfg):
    # Never fall back to an older year when the latest release is incomplete.
    j=fetch_annual_data(cfg)
    try:
        annual_rank(j,cfg)
    except ValueError:
        pass
    else:
        a=build_article(j,cfg)
        a["content_html"]+=f"<p>Identitas indikator BPS WebAPI: {cfg['id']}.</p>"
        return a
    latest=national_value(j,cfg)
    history=[latest]
    periods=available_periods(cfg["id"])
    for year,pid in periods[1:5]:
        if year!=history[-1][0]-1: break
        previous=get_bps(f"list/model/data/domain/0000/var/{cfg['id']}/th/{pid}",{"lang":"ind"})
        years=previous.get("tahun",[])
        if len(years)!=1 or str(years[0]["val"])!=pid or str(years[0]["label"])!=str(year): break
        try: history.append(national_value(previous,cfg))
        except ValueError: break
    if len(history)<3: raise ValueError("Data historis nasional kurang dari tiga tahun berurutan")
    year,value=latest; name=cfg["name"]; unit=cfg["unit"]
    title=f"Perkembangan {name} di Indonesia, {history[-1][0]}–{year}"
    lead=f"Berdasarkan data Badan Pusat Statistik (BPS), {name.lower()} di Indonesia pada {year} sebesar {fmt(value)} {unit}."
    if len(title)>100:
        title = f"Data {name} di Indonesia, {year}"
    if len(title)>100:
        title = title[:99].rsplit(" ", 1)[0]
    change=value-history[1][1]
    direction="naik" if change>0 else "turun" if change<0 else "tidak berubah"
    content=f"<p><strong>Dataloka.id</strong> - {esc(lead)}</p>"
    content+=f"<p>Dibandingkan {history[1][0]}, nilainya {direction} {fmt(abs(change))} {esc(unit)}.</p>"
    header="padding:12px 10px;background:#132856;color:#ffffff;text-align:left"
    cell="padding:12px 10px;border-bottom:1px solid #e2e8f0;color:#132856"
    content+=f"<h2>Data {esc(name)} di Indonesia</h2><div class='dataloka-data-table' style='max-width:100%;overflow-x:auto;border:1px solid #dce5ef;border-radius:14px'><table style='width:100%;min-width:280px;border-collapse:collapse'><thead><tr><th scope='col' style='{header}'>Tahun</th><th scope='col' style='{header}'>Nilai ({esc(unit)})</th></tr></thead><tbody>"
    for i,(y,v) in enumerate(reversed(history)):
        bg="#f2f7fc" if i%2 else "#ffffff"
        content+=f"<tr><th scope='row' style='{cell};background:{bg};text-align:left'>{y}</th><td style='{cell};background:{bg};text-align:right'>{fmt(v)}</td></tr>"
    content+="</tbody></table></div>"
    for field in ("def","note"):
        val=clean(j["var"][0].get(field) or "")
        if val: content+=f"<p>{esc(val)}</p>"
    content+=f"<p>Sumber: Badan Pusat Statistik (BPS), indikator WebAPI {cfg['id']}. Pengolahan: Dataloka.id.</p><p>{esc(cfg['source'])}</p>"
    return {"title":title,"slug":f"{cfg['slug']}-nasional-{year}","summary":lead[:300],
        "content_html":content,"seo":{"focus_keyphrase":name.lower(),"seo_title":title,
        "meta_description":lead[:157].rsplit(" ",1)[0]+"." if len(lead)>160 else lead},
        "source":cfg["source"],"period":str(year),"indicator_id":cfg.get("id"),"status":"draft","rows":[{"name":str(y),"value":str(v)} for y,v in history],
        "short_name":name,"unit":unit,"tags":cfg["tags"],"cover":False,"cover_asset":None}

def _wp_request_once(method, path, **kwargs):
    # Share the established Dataloka editorial REST client; do not change
    # WordPress permissions or bypass any access restriction.
    import sys
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from dataloka_editorial_publisher import WPClient
    user = os.environ.get("DATALOKA_WP_USERNAME")
    password = os.environ.get("DATALOKA_WP_APP_PASSWORD")
    if not user or not password:
        raise ValueError("Secrets WordPress belum lengkap")
    wp = WPClient(user, password)
    try:
        if "data" in kwargs:
            headers = {"Authorization": wp.auth, "Accept":"application/json",
                       "User-Agent":"DatalokaEditorialPublisher/1.0", **kwargs.get("headers",{})}
            req = Request(WP+path, data=kwargs["data"], method=method, headers=headers)
            with urlopen(req, timeout=45) as response:
                return json.loads(response.read(2_000_000).decode("utf-8"))
        return wp.call(method, path.lstrip("/"), params=kwargs.get("params"), payload=kwargs.get("json"))
    except HTTPError as exc:
        raise ValueError(f"WordPress HTTP {exc.code} pada {method} {path}") from None
    except RuntimeError as exc:
        if re.fullmatch(r"WordPress HTTP \d{3} for [A-Z]+ [a-zA-Z0-9/]+",str(exc)):
            raise ValueError(str(exc)) from None
        raise ValueError("WordPress REST client gagal; periksa log publisher") from None
    except (URLError,TimeoutError):
        raise ValueError("Koneksi WordPress gagal; periksa status sebelum retry") from None

def wp_request(method, path, **kwargs):
    # Retry safe reads only; a timed-out POST might already have created a draft.
    for attempt in range(3 if method == "GET" else 1):
        try:
            return _wp_request_once(method, path, **kwargs)
        except ValueError as exc:
            transient = (str(exc).startswith("Koneksi WordPress gagal") or
                         bool(re.match(r"WordPress HTTP (429|500|502|503|504|520|521|522|523|524)\b", str(exc))))
            if method != "GET" or not transient or attempt == 2:
                raise
            print(f"BPS_WP_READ_RETRY {path} attempt={attempt+1}", flush=True)
            time.sleep(2 ** (attempt+1))

GENERIC_COVER_DIR = Path(__file__).resolve().parent / "assets"
GENERIC_COVER_NAMES = (
    "bps-generic-01-kaca-pembesar.jpg",
    "bps-generic-02-kalkulator.jpg",
    "bps-generic-03-analisis-laporan.jpg",
    "bps-generic-04-laptop.jpg",
    "bps-generic-05-monitor.jpg",
    "bps-generic-06-tablet.jpg",
)

def with_generic_cover(article):
    # Stable random choice per article; retries keep the same image.
    # An incomplete bank must not disrupt existing draft production.
    if not all((GENERIC_COVER_DIR / name).is_file() for name in GENERIC_COVER_NAMES):
        return article
    name = random.Random(article["slug"]).choice(GENERIC_COVER_NAMES)
    return dict(article, cover=True, cover_asset="assets/" + name, generic_cover=True)

def render_cover(article):
    from PIL import Image, ImageDraw, ImageFont
    if article.get("cover_asset"):
        asset = (Path(__file__).resolve().parent / article["cover_asset"]).resolve()
        if not asset.is_relative_to(Path(__file__).resolve().parent) or not asset.is_file():
            raise ValueError("Aset gambar unggulan tidak ditemukan")
        raw = asset.read_bytes()
        if article.get("generic_cover") and len(raw) > 500000:
            raise ValueError("Aset gambar universal melebihi 500 KB")
        with Image.open(BytesIO(raw)) as im:
            width, height = im.size
            if width < 1200 or height < 675 or abs(width / height - 16 / 9) > .025 or im.format not in ("PNG", "JPEG"):
                raise ValueError("Aset gambar unggulan tidak memenuhi ukuran 16:9")
        return raw
    image = Image.new("RGB",(1600,900),"#132856")
    d = ImageDraw.Draw(image)
    def font(n,bold=True):
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans"+("-Bold" if bold else "")+".ttf",n)
    d.text((75,55),"DATALOKA.ID / DATA BPS",font=font(32),fill="#b3dcfd")
    d.text((75,120),"IPM menurut provinsi" if article["slug"].startswith("provinsi-ipm") else "Rata-rata lama sekolah",font=font(61),fill="#f2f2f2")
    d.text((75,205),f"38 provinsi Indonesia | {article['period']}"+(" | Usia 15 tahun ke atas" if article["slug"].startswith("provinsi-rata") else ""),font=font(31,False),fill="#b3dcfd")
    maxval=Decimal(article["rows"][0]["value"])
    for i,row in enumerate(article["rows"][:5]):
        y=305+i*100
        d.text((75,y),row["name"],font=font(28),fill="#f2f2f2")
        w=int(720*Decimal(row["value"])/maxval) if maxval else 0
        if w: d.rounded_rectangle((555,y,555+w,y+46),radius=9,fill="#b3dcfd")
        d.text((1300,y),fmt(Decimal(row["value"])),font=font(34),fill="#f2f2f2")
    d.text((75,839),"Sumber: Badan Pusat Statistik (BPS) | Pengolahan: Dataloka.id",font=font(25,False),fill="#b3dcfd")
    memory=BytesIO()
    image.save(memory,format="JPEG",quality=86,optimize=True)
    return memory.getvalue()

def upload_cover(article):
    slug=article["slug"]+"-dataloka"
    editorial_image = bool(article.get("cover_asset"))
    alt=(f"Ilustrasi warga lanjut usia beraktivitas di taman kota untuk data {article['short_name']} {article['period']}." if editorial_image
         else f"Grafik lima provinsi teratas berdasarkan {article['short_name']} pada {article['period']}, sumber BPS.")
    caption=("Ilustrasi warga lanjut usia beraktivitas di taman kota. Ilustrasi: Dataloka.id/AI." if editorial_image else alt)
    if article.get("generic_cover"):
        alt = f"Ilustrasi analisis data statistik untuk {article['short_name']} {article['period']}."
        caption = "Ilustrasi analisis data statistik. Ilustrasi: Dataloka.id/AI."
    found=wp_request("GET","/media",params={"slug":slug,"context":"edit","per_page":5})
    if found:
        if len(found)!=1 or found[0].get("alt_text")!=alt:
            raise ValueError("WordPress media slug sudah digunakan; periksa manual")
        return int(found[0]["id"])
    raw=render_cover(article)
    extension = "png" if editorial_image and article["cover_asset"].lower().endswith(".png") else "jpg"
    mime = "image/png" if extension == "png" else "image/jpeg"
    uploaded=wp_request("POST","/media",data=raw,headers={"Content-Type":mime,"Content-Disposition":f'attachment; filename="{slug}.{extension}"'})
    mid=int(uploaded["id"])
    confirmed=wp_request("POST",f"/media/{mid}",json={"alt_text":alt,"title":article["title"],"caption":caption,"description":"Ilustrasi editorial Dataloka.id." if editorial_image else "Infografik Dataloka.id berdasarkan data BPS."})
    if confirmed.get("alt_text")!=alt:
        raise ValueError("WordPress gagal menyimpan alt text")
    return mid

def slot_is_due(slot, now=None):
    if slot not in ("0630", "1130", "1600"):
        return False
    now = now or datetime.now(ZoneInfo("Asia/Jakarta"))
    local_now = now.astimezone(ZoneInfo("Asia/Jakarta"))
    pinned = os.environ.get("BPS_SLOT_DATE", "")
    day = pinned if pinned else local_now.strftime("%Y-%m-%d")
    today = local_now.strftime("%Y-%m-%d")
    if day < today:
        return True
    if day > today:
        return False
    minute = local_now.hour * 60 + local_now.minute
    return minute >= {"0630": 390, "1130": 690, "1600": 960}[slot]

def due_slots(now=None):
    now = now or datetime.now(ZoneInfo("Asia/Jakarta"))
    clock = now.hour * 60 + now.minute
    return [slot for slot, minute in (("0630", 390), ("1130", 690), ("1600", 960))
            if clock >= minute]

def slot_key(slot):
    if slot not in ("0630", "1130", "1600", "manual"):
        raise ValueError("Jadwal BPS tidak dikenal")
    pinned = os.environ.get("BPS_SLOT_DATE", "")
    if pinned:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", pinned):
            raise ValueError("Tanggal slot BPS tidak valid")
        datetime.strptime(pinned, "%Y-%m-%d")
        return pinned + ":" + slot
    now = datetime.now(ZoneInfo("Asia/Jakarta"))
    # A delayed scheduled run belongs to its most recent planned trigger,
    # not necessarily the local calendar date on which the runner starts.
    trigger_times = {"30 23 * * *": (6, 30), "45 23 * * *": (6, 45),
                     "30 4 * * *": (11, 30), "45 4 * * *": (11, 45),
                     "0 9 * * *": (16, 0), "15 9 * * *": (16, 15)}
    cron = os.environ.get("SCHEDULE_CRON", "")
    if os.environ.get("EVENT_NAME") == "schedule" and cron in trigger_times:
        hour, minute = trigger_times[cron]
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if scheduled > now:
            scheduled -= timedelta(days=1)
        now = scheduled
    return now.strftime("%Y-%m-%d") + ":" + slot


LEDGER_PATH = Path(__file__).resolve().parent / "slot_ledger.json"
LEDGER_API_PATH = "bps_evergreen/slot_ledger.json"
LEDGER_TERMINAL = {"DRAFT_VERIFIED", "EDITORIAL_PROTECTED", "DUPLICATE_RECONCILED", "SLOT_RECONCILED"}
LEDGER_PENDING = {"INTENT", "DRAFT_CREATED", "RETRY_PENDING"}

class SlotIntegrityError(ValueError):
    pass

def read_slot_ledger():
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError("Ledger privat BPS belum tersedia") from None
    except (json.JSONDecodeError, OSError):
        raise ValueError("Ledger slot BPS tidak dapat dibaca") from None
    if not isinstance(data, dict) or not isinstance(data.get("slots"), dict):
        raise ValueError("Struktur ledger slot BPS tidak valid")
    return data

def save_slot_entry(key, updates):
    """Optimistic, non-force update of the shared GitHub ledger."""
    token = os.environ.get("MANUAL_STATE_TOKEN", "")
    repository = os.environ.get("MANUAL_STATE_REPOSITORY", "")
    if not token or not re.fullmatch(r"[^/]+/[^/]+", repository):
        raise ValueError("Akses tulis ledger GitHub tidak tersedia")
    api = "https://api.github.com/repos/" + repository + "/contents/" + LEDGER_API_PATH
    headers = {"Accept": "application/vnd.github+json", "Authorization": "Bearer " + token,
               "X-GitHub-Api-Version": "2022-11-28"}
    for attempt in range(4):
        try:
            current = requests.get(api, headers=headers, params={"ref": "main"}, timeout=20, allow_redirects=False)
        except requests.RequestException:
            raise ValueError("Koneksi ledger GitHub gagal") from None
        if current.status_code == 404:
            raise ValueError("Ledger privat BPS tidak ditemukan; jangan lanjut")
        elif current.status_code == 200:
            try:
                remote = current.json()
                document = json.loads(__import__("base64").b64decode(remote["content"]).decode("utf-8"))
                blob_sha = remote["sha"]
            except (ValueError, KeyError, TypeError):
                raise ValueError("Ledger GitHub tidak valid") from None
            if not isinstance(document, dict) or not isinstance(document.get("slots"), dict):
                raise ValueError("Struktur ledger GitHub tidak valid")
        else:
            raise ValueError("GitHub ledger read failed with HTTP " + str(current.status_code))
        slots = document["slots"]
        previous = slots.get(key, {})
        if previous.get("status") in LEDGER_TERMINAL:
            merged = {**previous, **updates, "status": previous["status"]}
        else:
            merged = {**previous, **updates}
        slots[key] = merged
        encoded = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        payload = {"message": "chore(bps): record slot " + key,
                   "content": __import__("base64").b64encode(encoded.encode("utf-8")).decode("ascii"), "branch": "main"}
        if blob_sha:
            payload["sha"] = blob_sha
        try:
            response = requests.put(api, headers=headers, json=payload, timeout=20, allow_redirects=False)
        except requests.RequestException:
            raise ValueError("Koneksi ledger GitHub gagal") from None
        if response.status_code in (200, 201):
            LEDGER_PATH.write_text(encoded, encoding="utf-8")
            return merged
        if response.status_code not in (409, 422) or attempt == 3:
            raise ValueError("GitHub ledger write failed with HTTP " + str(response.status_code))
        time.sleep(2 ** attempt)
    raise ValueError("Ledger GitHub gagal setelah konflik berulang")

def _scan_wp_slot(key):
    day = key[:10]
    next_day = (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    marker = "dataloka-bps-slot:" + key
    today = datetime.now(ZoneInfo("Asia/Jakarta")).strftime("%Y-%m-%d")
    scan_end = day if day == today else next_day
    page_size, offset, found = 10, 0, []
    while True:
        posts = wp_request("GET", "/posts", params={"status": "any", "context": "edit",
            "after": day + "T00:00:00", "before": scan_end + "T23:59:59", "per_page": page_size,
            "offset": offset, "orderby": "id", "order": "asc", "_fields": "id,status,slug,date,content.raw"})
        if not isinstance(posts, list):
            raise ValueError("WordPress respons riwayat slot tidak valid")
        aliases = read_slot_ledger().get("legacy_post_aliases", {})
        for post in posts:
            raw = post.get("content", {}).get("raw") if isinstance(post, dict) else None
            if not isinstance(raw, str):
                raise ValueError("WordPress konten riwayat slot tidak valid")
            alias = aliases.get(str(post.get("id")))
            if alias:
                if alias == key:
                    found.append({k: post.get(k) for k in ("id", "status", "slug", "date")})
                continue
            if marker in raw:
                found.append({k: post.get(k) for k in ("id", "status", "slug", "date")})
        if len(posts) < page_size:
            return found
        offset += len(posts)

def _reconcile_slot_posts(key, found):
    ids = list(dict.fromkeys(int(p["id"]) for p in found if p.get("id")))
    if not ids:
        return
    primary = next((p for p in found if p.get("id") == min(ids)), found[0])
    status = "DUPLICATE_RECONCILED" if len(ids) > 1 else ("EDITORIAL_PROTECTED" if primary.get("status") == "publish" else "DRAFT_VERIFIED")
    save_slot_entry(key, {"status": status, "post_id": int(primary["id"]), "post_ids": ids,
                          "slug": primary.get("slug"), "wp_status": primary.get("status"),
                          "reconciled_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat()})

def slot_filled(key):
    ledger = read_slot_ledger()
    entry = ledger["slots"].get(key)
    if entry and entry.get("status") in LEDGER_TERMINAL:
        print("BPS_LEDGER_SLOT_ALREADY_COMPLETED", json.dumps({"slot": key, "post_id": entry.get("post_id"), "status": entry.get("status")}), flush=True)
        return True
    if entry and entry.get("status") in LEDGER_PENDING:
        post_id = entry.get("post_id")
        if post_id:
            try:
                post = wp_request("GET", f"/posts/{int(post_id)}", params={"context": "edit"})
            except ValueError:
                post = None
            if isinstance(post, dict) and post.get("id"):
                status = "EDITORIAL_PROTECTED" if post.get("status") == "publish" else "DRAFT_VERIFIED"
                save_slot_entry(key, {"status": status, "post_id": int(post["id"]), "slug": post.get("slug"),
                                      "wp_status": post.get("status"), "reconciled_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat()})
                print("BPS_LEDGER_RECONCILED", json.dumps({"slot": key, "post_id": post_id, "status": status}), flush=True)
                return True
        found = _scan_wp_slot(key)
        if found:
            _reconcile_slot_posts(key, found)
            return True
        print("BPS_STATUS RETRY_PENDING " + key, flush=True)
        raise SlotIntegrityError("Slot memiliki intent belum terekonsiliasi; cegah draft kedua")
    found = _scan_wp_slot(key)
    if found:
        _reconcile_slot_posts(key, found)
        print("BPS_SLOT_EXISTING", json.dumps({"slot": key, "id": found[0].get("id")}), flush=True)
        return True
    return False

def editorial_tags(article):
    # Two mandatory tags, then three topic-specific tags; no year-specific tags.
    topic = norm(article["short_name"])
    rules = [
        (r"rasio gini|gini ratio|ketimpangan", ("Rasio Gini", "Ketimpangan", "Ekonomi")),
        (r"miskin|kemiskinan", ("Kemiskinan", "Penduduk Miskin", "Sosial Ekonomi")),
        (r"pembangunan manusia|\bipm\b", ("IPM", "Pembangunan Manusia", "Kesejahteraan")),
        (r"harapan hidup", ("Umur Harapan Hidup", "Kesehatan", "Kependudukan")),
        (r"sekolah|pendidikan|literasi", ("Pendidikan", "Sekolah", "Pembangunan Manusia")),
        (r"pengangguran|angkatan kerja|tenaga kerja|pekerja|upah", ("Ketenagakerjaan", "Tenaga Kerja")),
        (r"kesehatan|sanitasi|air minum", ("Kesehatan", "Kesejahteraan")),
        (r"penduduk|demografi|kelahiran", ("Kependudukan", "Penduduk")),
        (r"pdrb|produk domestik|ekonomi", ("Ekonomi", "PDRB") if "pdrb" in topic else ("Ekonomi", "Sosial Ekonomi")),
        (r"pertanian|perkebunan|peternakan|perikanan", ("Pertanian",) if "pertanian" in topic else ()),
        (r"pariwisata|wisata", ("Pariwisata",)),
        (r"transportasi", ("Transportasi",)),
        (r"ekspor|impor", ("Perdagangan",)),
        (r"energi|listrik", ("Energi",)),
        (r"industri", ("Industri",)),
        (r"internet|telekomunikasi", ("Teknologi",)),
        (r"perumahan", ("Perumahan",)),
        (r"lingkungan", ("Lingkungan",)),
        (r"gender", ("Gender",)),
    ]
    result = ["BPS", "Featured"]
    def add(term):
        term = clean(term)
        if term and len(term) <= 70 and norm(term) not in {norm(t) for t in result}:
            result.append(term)
    matched = next((tags for pattern, tags in rules if re.search(pattern, topic)), ())
    for term in matched:
        add(term)
    add(article["short_name"])
    for term in article.get("tags", []):
        # Legacy defaults are unreliable for dynamic and IPM articles.
        if norm(term) in topic:
            add(term)
    for term in ("Indonesia" if "-nasional-" in article["slug"] else "Provinsi", "Data Statistik", "Indonesia"):
        add(term)
    return result[:5]

def dataset_fingerprint(article):
    payload = {"indicator": article.get("indicator_id"), "period": str(article.get("period")), "rows": article.get("rows")}
    return __import__("hashlib").sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()

CATEGORY_CACHE = {}

def resolve_editorial_category(article):
    topic = norm(article.get("short_name", "") + " " + article.get("title", ""))
    slug = "ekonomi" if re.search(r"ekonomi|pdrb|pertanian|perkebunan|peternakan|perikanan|daging|sapi|ayam|telur|ternak|pangan|industri|transportasi|perdagangan|ekspor|impor|upah|tenaga kerja|pengangguran", topic) else "humaniora"
    if slug not in CATEGORY_CACHE:
        categories = wp_request("GET", "/categories", params={"slug": slug, "context": "edit", "per_page": 5})
        if not isinstance(categories, list):
            raise ValueError("Kategori WordPress tidak valid")
        matches = [item for item in categories if item.get("slug") == slug]
        if len(matches) != 1:
            raise ValueError("Kategori WordPress tidak ditemukan atau ambigu")
        CATEGORY_CACHE[slug] = int(matches[0]["id"])
    return [CATEGORY_CACHE[slug]]

def resolve_editorial_tags(article):
    ids = []
    for term in editorial_tags(article):
        slug = re.sub(r"[^a-z0-9]+", "-", norm(term)).strip("-")
        if not slug:
            raise ValueError("WordPress tag tidak valid")
        terms = wp_request("GET", "/tags", params={"slug":slug,"context":"edit","per_page":5})
        if not isinstance(terms, list):
            raise ValueError("WordPress respons tag tidak valid")
        exact = [t for t in terms if t.get("slug")==slug]
        if len(exact)>1:
            raise ValueError("WordPress tag ambigu")
        if not exact:
            # Reuse an existing taxonomy term with the same name but a custom slug.
            terms = wp_request("GET", "/tags", params={"search":term,"per_page":50})
            if not isinstance(terms,list):
                raise ValueError("WordPress respons tag tidak valid")
            exact = [t for t in terms if norm(t.get("name",""))==norm(term)]
            if len(exact)>1:
                raise ValueError("WordPress tag ambigu")
        if exact:
            ident = int(exact[0]["id"])
        else:
            created = wp_request("POST", "/tags", json={"name":term,"slug":slug})
            if not isinstance(created,dict) or created.get("slug")!=slug:
                raise ValueError("WordPress tag baru tidak terverifikasi")
            ident = int(created["id"])
        if ident <= 0 or ident in ids:
            raise ValueError("WordPress ID tag tidak unik")
        ids.append(ident)
    if len(ids)!=5:
        raise ValueError("WordPress lima tag belum terverifikasi")
    return ids

def draft(article, slot="manual", slot_prechecked=False):
    key = slot_key(slot)
    if not slot_is_due(slot):
        return {"result": "NO_SLOT_DUE", "slot": slot}
    if not slot_prechecked and slot_filled(key):
        return {"result": "skip-slot", "slot": slot}
    existing = wp_request("GET", "/posts", params={"slug": article["slug"], "status": "any", "context": "edit", "per_page": 5})
    if not isinstance(existing, list):
        raise ValueError("Pemeriksaan duplikasi tidak valid")
    if existing:
        # A slug match blocks this topic, not the whole slot. Only the slot
        # marker, recorded intent or an explicit alias can reconcile a post.
        return {"result": "skip-existing", "slug": article["slug"], "id": existing[0].get("id")}
    tag_ids = resolve_editorial_tags(article)
    category_ids = resolve_editorial_category(article)
    article = with_generic_cover(article)
    media_id, cover_failed = 0, False
    if article.get("cover"):
        try:
            media_id = upload_cover(article)
        except Exception:
            cover_failed = True
            print("BPS_COVER_WARNING: gambar unggulan belum tersedia; lanjutkan draft")
    seo = article["seo"]
    meta = {"_yoast_wpseo_focuskw": seo["focus_keyphrase"], "_yoast_wpseo_title": seo["seo_title"], "_yoast_wpseo_metadesc": seo["meta_description"]}
    fingerprint = dataset_fingerprint(article)
    intent = {"status": "INTENT", "slot": key, "indicator_id": article.get("indicator_id"),
              "period": article.get("period"), "scope": "provinsi" if "38 provinsi" in article.get("content_html", "").lower() else "nasional",
              "dataset_fingerprint": fingerprint, "slug": article["slug"], "category_ids": category_ids,
              "tag_ids": tag_ids, "featured_media_id": media_id, "yoast_verified": False,
              "attempts": int(read_slot_ledger()["slots"].get(key, {}).get("attempts", 0)) + 1,
              "intent_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat()}
    save_slot_entry(key, intent)
    try:
        post = wp_request("POST", "/posts", json={"title": article["title"], "slug": article["slug"],
            "excerpt": article["summary"], "content": article["content_html"] + f"\n<!-- dataloka-bps-slot:{key} -->",
            "status": "draft", "categories": category_ids, "tags": tag_ids, "featured_media": media_id, "meta": meta})
    except Exception as exc:
        status_match = re.search(r"WordPress HTTP (\\d{3})", str(exc))
        safe_reject = bool(status_match and status_match.group(1)[0] == "4" and status_match.group(1) not in ("429",))
        new_status = "FAILED_SAFE" if safe_reject else "RETRY_PENDING"
        save_slot_entry(key, {"status": new_status, "failure_class": "definitive_rejection" if safe_reject else "ambiguous_post_result",
                              "last_attempt_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat()})
        print("BPS_STATUS " + new_status + " " + key, flush=True)
        raise SlotIntegrityError("WordPress POST belum dapat dipastikan; sistem menahan draft kedua") from None
    if not isinstance(post, dict) or not post.get("id"):
        save_slot_entry(key, {"status": "RETRY_PENDING", "failure_class": "missing_post_id"})
        raise SlotIntegrityError("WordPress POST tidak mengembalikan ID; slot ditahan untuk rekonsiliasi")
    save_slot_entry(key, {"status": "DRAFT_CREATED", "post_id": int(post["id"]), "slug": post.get("slug"),
                          "wp_status": post.get("status"), "created_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat()})
    if post.get("status") != "draft" or post.get("slug") != article["slug"]:
        raise SlotIntegrityError("Status/slug draft perlu rekonsiliasi")
    confirmed = wp_request("GET", f"/posts/{post['id']}", params={"context": "edit"})
    if confirmed.get("status") not in ("draft", "publish") or confirmed.get("slug") != article["slug"]:
        raise SlotIntegrityError("Status WordPress perlu rekonsiliasi")
    seo_ok = all(str((confirmed.get("meta") or {}).get(k, "")) == v for k, v in meta.items())
    media_ok = int(confirmed.get("featured_media") or 0) == media_id
    categories_ok = sorted(confirmed.get("categories") or []) == sorted(category_ids)
    tags_ok = sorted(confirmed.get("tags") or []) == sorted(tag_ids)
    if not seo_ok or not tags_ok or not categories_ok:
        raise SlotIntegrityError("Metadata WordPress draft perlu pemulihan pada post yang sama")
    final_status = "EDITORIAL_PROTECTED" if confirmed.get("status") == "publish" else "DRAFT_VERIFIED"
    save_slot_entry(key, {"status": final_status, "post_id": int(post["id"]), "slug": article["slug"],
                          "wp_status": confirmed.get("status"), "featured_media_id": int(confirmed.get("featured_media") or 0),
                          "yoast_verified": seo_ok, "categories_verified": categories_ok, "tags_verified": tags_ok,
                          "verified_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat()})
    return {"result": "draft-created", "id": post["id"], "slug": article["slug"], "yoast_verified": seo_ok,
            "featured_image_verified": bool(media_id and media_ok),
            "featured_image_status": "attached" if media_id and media_ok else ("failed" if cover_failed or media_id else "manual"),
            "tags": tag_ids, "categories": confirmed.get("categories", [])}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--draft",action="store_true")
    p.add_argument("--due-slots",action="store_true",help="List current WIB slots already due, without network access")
    p.add_argument("--slot",choices=("0630","1130","1600","manual"),default="manual")
    args=p.parse_args()
    if args.due_slots:
        print(" ".join(due_slots()))
        return
    if args.draft and os.environ.get("BPS_ALLOW_DRAFTS")!="true":
        raise SystemExit("Mode draft belum diizinkan oleh variabel repository BPS_ALLOW_DRAFTS")
    OUT.mkdir(exist_ok=True)
    report=[]
    created = False
    if args.draft:
        print("BPS_SLOT_CHECK " + slot_key(args.slot), flush=True)
    if args.draft and not slot_is_due(args.slot):
        report.append({"result":"NO_SLOT_DUE","slot":args.slot})
        (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False))
        return
    try:
        already_filled = args.draft and slot_filled(slot_key(args.slot))
    except SlotIntegrityError as exc:
        report.append({"result":"RETRY_PENDING","slot":slot_key(args.slot),"reason":str(exc)})
        (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False))
        sys.exit(1)
    if already_filled:
        report.append({"result":"SLOT_ALREADY_COMPLETED","slot":args.slot})
        (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False))
        return
    fallback=[item for item in CATALOG if not item.get("retired")]
    random.Random(slot_key(args.slot)).shuffle(fallback)
    try:
        dynamic=discover_candidates(slot_key(args.slot))
    except (ValueError,KeyError,TypeError,IndexError,AttributeError):
        dynamic=[]
        report.append({"result":"discovery-blocked","reason":"Katalog dinamis belum tersedia; gunakan katalog terverifikasi"})
    used = {(item.get("indicator_id"), str(item.get("period"))) for item in read_slot_ledger()["slots"].values() if item.get("status") in LEDGER_TERMINAL}
    candidates = [item for item in CURATED_SOCIAL + fallback + dynamic if (item.get("id"), str(item.get("period", ""))) not in used]
    for cfg in candidates:
        try:
            if cfg.get("dynamic"):
                article=dynamic_article(cfg)
            else:
                history=[]
                latest_j=None
                for index,j in enumerate(fetch_history(cfg)):
                    if index == 0:
                        diagnostic=metadata_diagnostics(j,cfg)
                        diagnostic["sample_cells"]=[{"key":str(k)[:24],"value":str(v)[:30]} for k,v in list(j.get("datacontent",{}).items())[:3]]
                        (OUT/f"metadata-{cfg['id']}.json").write_text(json.dumps(diagnostic,ensure_ascii=False,indent=2),encoding="utf-8")
                        print("BPS_METADATA "+json.dumps(diagnostic,ensure_ascii=False))
                    try:
                        year,rows,_,_=annual_rank(j,cfg)
                        if latest_j is None:
                            latest_j=j
                        history.append((year,rows))
                    except ValueError as exc:
                        # Older years can predate the 38-province boundaries; a
                        # newest-year partial release may fall back to the prior year.
                        if str(exc).startswith(("Cakupan 38 provinsi", "Data terbaru tidak lengkap")):
                            report.append({"indicator":cfg["id"],"result":"period-skipped","period":str(j.get("tahun",[{}])[0].get("label","")),"reason":str(exc)})
                            continue
                        raise
                if not history:
                    raise ValueError("Data historis dengan 38 provinsi tidak tersedia")
                j=latest_j
                # Editorial floor based on known source releases, not just endpoint recency.
                year = int(j["tahun"][0]["label"])
                floor = max(cfg.get("min_year", 0), datetime.now(ZoneInfo("Asia/Jakarta")).year - 2)
                if year < floor:
                    raise ValueError(f"Data periode {year} lebih lama dari batas editorial {floor}")
                article=build_article(j,cfg,history)
            # Curated candidates may not have a period until their data resolves.
            # Skip an already completed topic before rendering or writing to WordPress.
            resolved_topic = (article.get("indicator_id", cfg.get("id")), str(article.get("period", "")))
            if args.draft and resolved_topic in used:
                report.append({"result":"skip-existing-topic","indicator":resolved_topic[0],"period":resolved_topic[1]})
                continue
            article = with_generic_cover(article)
            if article["cover"]:
                try:
                    (OUT/(article["slug"]+".jpg")).write_bytes(render_cover(article))
                except Exception:
                    # Keep data and article validation independent of image rendering.
                    print("BPS_COVER_WARNING: pratinjau gambar gagal; lanjutkan artikel")
            (OUT/(article["slug"]+".json")).write_text(json.dumps(article,ensure_ascii=False,indent=2),encoding="utf-8")
            result=draft(article,args.slot,slot_prechecked=True) if args.draft else {"result":"preview","slug":article["slug"]}
            report.append(result)
            if result["result"]=="skip-slot":
                created=True
                break
            if result["result"] == "draft-created":
                print("BPS_DRAFT_CONFIRMED " + json.dumps({"slot":slot_key(args.slot), **result},ensure_ascii=False), flush=True)
                created=True
                break
            if result["result"] == "preview":
                created=True
                continue
        except SlotIntegrityError as e:
            report.append({"indicator":cfg.get("id"),"result":"RETRY_PENDING","reason":str(e)})
            break
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
            # Never stringify arbitrary API exceptions; they could include credentials.
            report.append({"indicator":cfg["id"],"result":"blocked","reason":str(e) if type(e) is ValueError and str(e).startswith(("BPS ","Respons ","Koneksi ","ID/","Satuan ","Dimensi ","Periode ","Cakupan ","Metadata ","Tahun ","Data ","Secrets ","WordPress ","Pemeriksaan ","Kategori ","Status/")) else "Respons/metadata tidak sesuai; perlu verifikasi"})
    (OUT/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False))
    if not created:
        if args.draft:
            print("BPS_NO_NEW_DRAFT: slot belum terisi; semua kandidat ditolak atau sudah ada")
        sys.exit(1)

if __name__=="__main__": main()
