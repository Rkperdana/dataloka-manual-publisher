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
