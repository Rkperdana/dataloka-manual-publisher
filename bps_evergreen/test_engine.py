import unittest
from engine import CATALOG, PROVINCES, annual_rank, build_article

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.cfg=CATALOG[0]
        self.data={"var":[{"val":494,"label":self.cfg["label"],"unit":"","note":"","def":""}],
                   "turvar":[{"val":0,"label":"Total"}],
                   "turtahun":[{"val":0,"label":"Tahun"}],
                   "tahun":[{"val":125,"label":"2025"}],"labelvervar":"Provinsi",
                   "vervar":[{"val":int(c),"label":n} for c,n in PROVINCES.items()]+[{"val":9999,"label":"Indonesia"}],
                   "datacontent":{c+"49401250":70+i/10 for i,c in enumerate(PROVINCES)}}
    def test_rank_complete(self):
        year,rows,_,_=annual_rank(self.data,self.cfg)
        self.assertEqual(year,"2025")
        self.assertEqual(len(rows),38)
        self.assertGreater(rows[0][1],rows[-1][1])
        self.assertNotIn("Indonesia",[r[0] for r in rows])
        self.assertEqual(build_article(self.data,self.cfg)["status"],"draft")
    def test_responsive_rank_table(self):
        html=build_article(self.data,self.cfg)["content_html"]
        self.assertIn("class='dataloka-data-table'",html)
        self.assertIn("overflow-x:auto",html)
        self.assertIn("aria-label=",html)
        self.assertIn("38 provinsi",html)
        self.assertEqual(html.count("<th scope='row'"),38)
        self.assertEqual(html.count("<tr>"),39)
        self.assertEqual(html.count("<th scope='col'"),3)
        self.assertIn("#132856",html)
        self.assertIn("#f2f7fc",html)
        self.assertIn("Sumber: Badan Pusat Statistik (BPS)",html)
    def test_historical_comparison_uses_validated_values(self):
        year, rows, _, _ = annual_rank(self.data,self.cfg)
        earlier = [(name,value-1) for name,value in rows]
        content=build_article(self.data,self.cfg,[("2024",earlier),(year,rows)])["content_html"]
        self.assertIn("Perkembangan Indeks Pembangunan Manusia",content)
        self.assertIn("2024:",content)
        self.assertIn("2025:",content)
    def test_missing_blocks(self):
        del self.data["datacontent"][next(iter(self.data["datacontent"]))]
        with self.assertRaises(ValueError): annual_rank(self.data,self.cfg)
    def test_wrong_indicator_blocks(self):
        self.data["var"][0]["label"]="Wrong"
        with self.assertRaises(ValueError): annual_rank(self.data,self.cfg)
