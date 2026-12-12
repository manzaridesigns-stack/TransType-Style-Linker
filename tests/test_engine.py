# encoding: utf-8
import io
import json
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "TransType Style Linker.glyphsPlugin",
        "Contents",
        "Resources",
    ),
)

import plugin as tsl  # noqa: E402


class MockCustomParameter:
    def __init__(self, name, value):
        self.name = name
        self.value = value


class MockCustomParameters:
    """Faithfully mirrors Glyphs' CustomParametersProxy (ordered list + dict indexing)."""

    def __init__(self, initial=None):
        self._items = []
        if isinstance(initial, dict):
            for k, v in initial.items():
                self._items.append(MockCustomParameter(k, v))
        elif initial:
            for item in initial:
                self._items.append(item)

    def __getitem__(self, key):
        for item in self._items:
            if item.name == key:
                return item.value
        raise KeyError(key)

    def __setitem__(self, key, value):
        for item in self._items:
            if item.name == key:
                item.value = value
                return
        self._items.append(MockCustomParameter(key, value))

    def __delitem__(self, key):
        for idx, item in enumerate(self._items):
            if item.name == key:
                del self._items[idx]
                return
        raise KeyError(key)

    def __contains__(self, key):
        return any(item.name == key for item in self._items)

    def __iter__(self):
        return iter(list(self._items))

    def append(self, param):
        self._items.append(param)

    def remove(self, param):
        self._items.remove(param)


tsl.GSCustomParameter = MockCustomParameter


class MockMaster:
    def __init__(self, name, master_id):
        self.name = name
        self.id = master_id


class MockGSInstance:
    def __init__(self, name, weightClass=400, widthClass=5, type_val=0, active=True, params=None):
        self.name = name
        self.type = type_val
        self.active = active
        self.weightClass = weightClass
        self.widthClass = widthClass
        self.linkStyle = ""
        self.isBold = False
        self.isItalic = False
        self.customParameters = MockCustomParameters(params)


class MockGSFont:
    def __init__(self, familyName="TestFamily", versionMajor=1, versionMinor=0):
        self.familyName = familyName
        self.versionMajor = versionMajor
        self.versionMinor = versionMinor
        self.instances = []
        self.masters = [
            MockMaster("Thin", "m-thin"),
            MockMaster("Regular", "m-reg"),
            MockMaster("Bold", "m-bold"),
        ]
        self.customParameters = MockCustomParameters()

    def disableUpdateInterface(self):
        pass

    def enableUpdateInterface(self):
        pass


class TestEngineV3(unittest.TestCase):
    def _build_grasso_font(self):
        font = MockGSFont("Grasso")
        font.customParameters["Has WWS Names"] = True
        font.instances.append(MockGSInstance("Grasso Variable", type_val=1))

        widths = ["", "SemiCondensed", "Condensed"]
        weights = ["Thin", "Light", "Regular", "Medium", "Bold", "Heavy"]
        for wd in widths:
            for wt in weights:
                u_name = re.sub(r"\s+", " ", f"{wt} {wd}".strip())
                font.instances.append(
                    MockGSInstance(
                        u_name,
                        params={
                            "weightClass": 999,
                            "Has WWS Names": True,
                        },
                    )
                )
                raw_i = f"{wt} {wd} Ita".strip() if wt != "Regular" else (f"{wd} Ita".strip() if wd else "Regular Ita")
                i_name = re.sub(r"\s+", " ", raw_i)
                font.instances.append(MockGSInstance(i_name))
        return font

    def test_myfonts_preset_full_family(self):
        font = self._build_grasso_font()
        engine = tsl.Engine(font, tsl.PRESET_BY_KEY["myfonts"], trust_existing=False)
        issues = engine.audit()
        errors = [i for i in issues if i.severity == "error"]
        self.assertEqual(errors, [], f"Unexpected errors: {[i.message for i in errors]}")

        problems = engine.apply()
        self.assertEqual(problems, [])
        self.assertEqual(engine.verify(), [])

        # Font-level cleanup and Variable Font Origin
        self.assertNotIn("Has WWS Names", font.customParameters)
        self.assertEqual(font.customParameters["Variable Font Origin"], "m-reg")

        # Variable font configuration
        vf = next(i for i in font.instances if i.type == 1)
        self.assertEqual(vf.customParameters["preferredFamilyName"], "Grasso")
        self.assertEqual(vf.customParameters["preferredSubfamilyName"], "Variable")
        self.assertEqual(vf.customParameters["postscriptFontName"], "GrassoVF")
        self.assertEqual(vf.customParameters["styleMapFamilyName"], "Grasso VF")
        self.assertEqual(vf.customParameters["styleMapStyleName"], "regular")

        # Unique PS names (<= 29) and Unique ID 17 subfamilies
        ps_names = [i.customParameters["postscriptFontName"] for i in font.instances]
        sub_names = [i.customParameters["preferredSubfamilyName"] for i in font.instances]
        self.assertEqual(len(ps_names), len(set(ps_names)))
        self.assertEqual(len(sub_names), len(set(sub_names)))
        for ps in ps_names:
            self.assertLessEqual(len(ps), 29)

        # Windows styleMapFamilyName <= 31 and abbreviated on MyFonts preset
        sc_reg = next(i for i in font.instances if i.name == "Regular SemiCondensed")
        sc_bold_ita = next(i for i in font.instances if i.name == "Bold SemiCondensed Ita")
        self.assertEqual(sc_reg.customParameters["styleMapFamilyName"], "Grasso SemiCond")
        self.assertEqual(sc_bold_ita.customParameters["styleMapFamilyName"], "Grasso SemiCond")
        self.assertEqual(sc_bold_ita.linkStyle, "Regular SemiCondensed")
        self.assertTrue(sc_bold_ita.isBold)
        self.assertTrue(sc_bold_ita.isItalic)

    def test_camelcase_width_isolation_and_linking(self):
        font = MockGSFont("Mirano Type System")
        data = [
            ("Thin", 100, 5), ("ThinItalic", 100, 5),
            ("Regular", 400, 5), ("RegularItalic", 400, 5),
            ("Bold", 700, 5), ("BoldItalic", 700, 5),
            ("ThinCondensed", 100, 3), ("ThinCondensedItalic", 100, 3),
            ("Condensed", 400, 3), ("CondensedItalic", 400, 3),
            ("BoldCondensed", 700, 3), ("BoldCondensedItalic", 700, 3),
            ("SemiCondensed", 400, 4), ("SemiCondensedItalic", 400, 4),
            ("BoldSemiCondensed", 700, 4), ("BoldSemiCondensedItalic", 700, 4),
        ]
        for name, wc, wd in data:
            font.instances.append(MockGSInstance(name, weightClass=wc, widthClass=wd))

        engine = tsl.Engine(font, tsl.PRESET_BY_KEY["myfonts"])
        by_name = {s.name: s for s in engine.styles}

        for s in engine.styles:
            if "Italic" in s.name:
                self.assertTrue(s.is_italic, f"{s.name} not marked italic")
            self.assertLessEqual(len(s.win_family), 31)
            self.assertLessEqual(len(s.ps_name), 29)

        self.assertEqual(by_name["RegularItalic"].link, "Regular")
        self.assertEqual(by_name["BoldItalic"].link, "Regular")
        self.assertEqual(by_name["CondensedItalic"].link, "Condensed")
        self.assertEqual(by_name["BoldCondensedItalic"].link, "Condensed")
        self.assertEqual(by_name["BoldSemiCondensedItalic"].link, "SemiCondensed")
        self.assertEqual([i for i in engine.audit() if i.severity == "error"], [])

    def test_adobe_and_google_presets(self):
        font = MockGSFont("Chotto")
        for name in ("Regular", "Italic", "Bold", "Bold Italic", "SemiBold", "SemiBold Italic", "Condensed Regular", "Heavy"):
            font.instances.append(MockGSInstance(name))

        # Adobe preset omits redundant preferred names on core RIBBI
        adobe_engine = tsl.Engine(font, tsl.PRESET_BY_KEY["adobe"])
        adobe_by_name = {s.name: s for s in adobe_engine.styles}
        self.assertFalse(adobe_by_name["Regular"].write_preferred)
        self.assertFalse(adobe_by_name["Bold Italic"].write_preferred)
        self.assertTrue(adobe_by_name["SemiBold"].write_preferred)
        self.assertEqual(adobe_by_name["Condensed Regular"].pref_family, "Chotto")

        # Google Fonts preset folds width into family name and checks weight names
        gf_engine = tsl.Engine(font, tsl.PRESET_BY_KEY["google"])
        gf_by_name = {s.name: s for s in gf_engine.styles}
        self.assertEqual(gf_by_name["Condensed Regular"].pref_family, "Chotto Condensed")
        self.assertEqual(gf_by_name["SemiBold"].sub_name, "SemiBold")
        gf_warnings = [i for i in gf_engine.audit() if i.check == "Google Fonts weight"]
        self.assertEqual(len(gf_warnings), 1)
        self.assertEqual(gf_warnings[0].styles[0].name, "Heavy")

    def test_long_names_abbreviate_without_duplicates(self):
        font = MockGSFont("Antigravity Sans")
        font.instances.append(MockGSInstance("Extra Condensed ExtraBold"))
        font.instances.append(MockGSInstance("Chotto Semi Condensed Thin"))  # edge token case

        engine = tsl.Engine(font, tsl.PRESET_BY_KEY["myfonts"])
        for s in engine.styles:
            self.assertLessEqual(len(s.win_family), 31)
            self.assertLessEqual(len(s.ps_name), 29)
            words = [w.lower() for w in s.win_family.split()]
            self.assertEqual(len(words), len(set(words)), f"Duplicate token in {s.win_family}")

    def test_audit_conflict_and_revert_undo(self):
        font = MockGSFont("Morvik")
        font.customParameters["Has WWS Names"] = True
        font.instances.extend([
            MockGSInstance("Regular", params={"preferredFamilyName": "OrigFam", "Name Table Entry": "6;OrigPS"}),
            MockGSInstance("Italic"),
            MockGSInstance("Bold"),
            MockGSInstance("Bold Italic"),
        ])
        # Add an extra unrelated Name Table Entry to ensure it is preserved
        font.instances[0].customParameters.append(MockCustomParameter("Name Table Entry", "9;Designer Name"))

        engine = tsl.Engine(font, tsl.PRESET_BY_KEY["myfonts"], trust_existing=False)
        bold = next(s for s in engine.styles if s.name == "Bold")
        engine.set_role(bold, "R")
        # Force same win_family to provoke a RIBBI slot collision
        bold.win_family = "Morvik"
        issues = engine.audit()
        self.assertTrue(any(i.severity == "error" and i.check == "Style grouping" for i in issues))

        # Re-create clean engine, apply, verify, then restore
        clean = tsl.Engine(font, tsl.PRESET_BY_KEY["myfonts"], trust_existing=False)
        clean.apply()
        self.assertEqual(clean.verify(), [])
        self.assertEqual(font.instances[0].customParameters["postscriptFontName"], "Morvik-Regular")
        preserved = [p.value for p in font.instances[0].customParameters if p.name == "Name Table Entry" and p.value.startswith("9;")]
        self.assertEqual(preserved, ["9;Designer Name"])

        self.assertEqual(clean.restore(clean.undo), [])
        self.assertEqual(font.customParameters["Has WWS Names"], True)
        self.assertEqual(font.instances[0].customParameters["preferredFamilyName"], "OrigFam")
        restored_entries = [p.value for p in font.instances[0].customParameters if p.name == "Name Table Entry"]
        self.assertIn("6;OrigPS", restored_entries)
        self.assertIn("9;Designer Name", restored_entries)

    def test_inactive_instances_are_skipped(self):
        font = MockGSFont("SkippedTest")
        font.instances.append(MockGSInstance("Regular", active=True))
        font.instances.append(MockGSInstance("Legacy Draft", active=False))
        engine = tsl.Engine(font, tsl.PRESET_BY_KEY["myfonts"])
        self.assertEqual(len(engine.styles), 1)
        self.assertEqual(engine.skipped, 1)

    def test_fontdata_namecheck_parses_matches_and_trademark(self):
        api_payload = {
            "data": {
                "query": "Helvetica",
                "confidence": {"1.0": 9, "0.9": 12, "0.8": 46, "0.5": 98},
                "trademark": "MONOTYPE IMAGING INC.",
            }
        }
        html_doc = """
        <div class="row"><div class="col-lg-12 text-left">
        <h2 class="pt-5">Results for »Helvetica«</h2>
        <h3 class="pt-5">Trademark</h3>
        <p>»Helvetica« had been registered as trademark by MONOTYPE IMAGING INC. on Aug. 03, 1982, serial no. 73301498.</p>
        <p>Myfonts.com lists »<a href="https://www.myfonts.com/fonts/linotype/helvetica/">Helvetica®</a>«<br/>
        <span class="text-muted">designed by Matthew Carter published by Linotype</span></p>
        <h3 class="pt-5 pb-2">Similar typeface names</h3>
        <p>Helvetica, Helvetia, Helvetic</p>
        <h3 class="pt-5 pb-2">Partial matches <span class="text-muted">49 total</span></h3>
        <p>Fonts.com lists »<a href="https://www.fonts.com/helvetica-neue">Helvetica Neue</a>«<br/>
        <span class="text-muted">published by Linotype</span></p>
        <h3 class="pt-5 pb-2">Behance projects <span class="text-muted">20 total</span></h3>
        <p>Behance lists »Fake Behance Project«</p>
        </div></div>
        """

        def fake_urlopen(req, timeout=6.0, context=None):
            body = json.dumps(api_payload) if "/api/" in req.full_url else html_doc
            resp = io.BytesIO(body.encode("utf-8"))
            resp.__enter__ = lambda s: s
            resp.__exit__ = lambda s, *a: False
            return resp

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as mocked:
            res = tsl.check_fontdata_name("Helvetica")

        self.assertEqual(mocked.call_args_list[0][0][0].full_url, "https://namecheck.fontdata.com/api/?q=Helvetica")
        self.assertEqual(res["exact"], 1)
        self.assertEqual(res["similar"], 2)  # 'Helvetica' deduped from Similar since Exact exists
        self.assertEqual(res["partial"], 49)
        self.assertEqual(res["confidence"]["0.9"], 12)
        self.assertEqual(res["trademark"], "MONOTYPE IMAGING INC.")
        self.assertIn("73301498", res["trademark_detail"])
        names = [(m["kind"], m["name"], m["source"]) for m in res["matches"]]
        self.assertIn(("Trademark", "Helvetica", "USPTO"), names)
        self.assertIn(("Exact", "Helvetica®", "Myfonts.com"), names)
        self.assertIn(("Similar", "Helvetia", "Fontdata"), names)
        self.assertIn(("Partial", "Helvetica Neue", "Fonts.com"), names)
        self.assertFalse(any(m["name"] == "Fake Behance Project" for m in res["matches"]))
        self.assertEqual(res["url"], "https://namecheck.fontdata.com/?q=Helvetica")

    def test_fontdata_namecheck_unused_and_validation(self):
        payload = {
            "data": {
                "query": "BrandNewFace",
                "confidence": {"1.0": 0, "0.9": 0, "0.8": 0},
                "trademark": False,
            }
        }
        fake_resp = io.BytesIO(json.dumps(payload).encode("utf-8"))
        fake_resp.__enter__ = lambda s: s
        fake_resp.__exit__ = lambda s, *a: False

        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            res = tsl.check_fontdata_name("BrandNewFace")
        self.assertEqual(res["exact"], 0)
        self.assertEqual(res["similar"], 0)
        self.assertFalse(res["trademark"])

        with self.assertRaises(ValueError):
            tsl.check_fontdata_name("   ")

        err_resp = io.BytesIO(json.dumps({"error": {"message": "Rate limited"}}).encode("utf-8"))
        err_resp.__enter__ = lambda s: s
        err_resp.__exit__ = lambda s, *a: False
        with mock.patch("urllib.request.urlopen", return_value=err_resp):
            with self.assertRaises(RuntimeError):
                tsl.check_fontdata_name("Any")


if __name__ == "__main__":
    unittest.main()
