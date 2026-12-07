from datetime import date
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dataloka_gold_news import (parse_html, checked_snapshot, make_request,
                               movement, find_previous, read_history)


def fixture(d='Rabu, 18 November 2026', zero=False):
    chunks=['<html><body><nav>GALERI 24 ANTAM UBS</nav>']
    for brand, sell, back in [('GALERI 24', '2.434.000','2.291.000'),
                              ('ANTAM','2.552.000','2.266.000'),
                              ('UBS','2.458.000','2.266.000')]:
        p='0' if brand=='UBS' and zero else sell
        chunks.append(f'<div>Diperbarui {d}</div><h2>Harga {brand}</h2>'
                      '<p>Berat Harga Jual Harga Buyback</p>'
                      '<div>0.5 Rp1.300.000 Rp1.100.000</div>'
                      f'<div>1 Rp{p} Rp{back}</div>'
                      '<div>2 Rp5.000.000 Rp4.500.000</div>')
    return ''.join(chunks) + '</body></html>'


class GoldNewsTests(unittest.TestCase):
    def test_prices_and_date(self):
        result=parse_html(fixture())
        self.assertEqual(result['ANTAM']['weights']['1.0']['sell'], 2552000)
        self.assertEqual(result['UBS']['date'], '2026-11-18')
        self.assertEqual(len(result['GALERI 24']['weights']),3)

    def test_publishing_guard_stale_date(self):
        with self.assertRaises(ValueError):
            checked_snapshot(parse_html(fixture()), date(2026,11,19))

    def test_publishing_guard_cross_date(self):
        with self.assertRaises(ValueError):
            parse_html(fixture().replace('Diperbarui Rabu, 18 November 2026</div><h2>Harga UBS',
                                         'Diperbarui Selasa, 17 November 2026</div><h2>Harga UBS'))

    def test_publishing_guard_zero_price(self):
        with self.assertRaises(ValueError):
            parse_html(fixture(zero=True))

    def test_missing_brand(self):
        with self.assertRaises(ValueError):
            parse_html(fixture().replace('<h2>Harga UBS</h2>', '<h2>Harga PRODUK LAIN</h2>'))

    def test_first_day_no_fake_price_change(self):
        snap=parse_html(fixture())
        req=make_request(snap, date(2026,11,18))
        self.assertIn('belum dapat dihitung',req['content_html'])
        self.assertNotIn('dibandingkan dengan data',req['content_html'].lower())
        self.assertTrue(len(req['summary']) <= 300)
        self.assertTrue(len(req['seo']['meta_description']) <= 160)
        self.assertIn('Antam',req['title'])
        self.assertIn('harga jual',req['content_html'])

    def test_comparison(self):
        before=parse_html(fixture('Selasa, 17 November 2026'))
        before['ANTAM']['weights']['1.0']['sell']=2522000
        now=parse_html(fixture())
        req=make_request(now,date(2026,11,18),(date(2026,11,17),before))
        self.assertIn('naik Rp30.000',req['content_html'])
        self.assertIn('17 November 2026',req['content_html'])
        self.assertIn('tidak berubah',req['content_html'])

    def test_movement(self):
        self.assertIn('turun Rp10.000',movement(990000,1000000))
        self.assertEqual(movement(1000000,1000000),'tidak berubah')

    def test_prev_no_future_comparison(self):
        entry=parse_html(fixture())
        hist={'version':1,'dates':{'2026-11-19':entry}}
        self.assertIsNone(find_previous(hist,date(2026,11,18)))

if __name__ == '__main__':
    unittest.main()


