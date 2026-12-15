# TypeName & Linker

Native General Plugin and standalone Python script for **Glyphs 3 & 4** that combines OpenType `name` table & 4-way RIBBI style linking automation with built-in typeface availability & USPTO trademark checking (`namecheck.fontdata.com`).

---

## Why Use It

Configuring multi-weight, multi-width, and variable font families manually often triggers distributor QA errors and Windows/Office font-menu bugs—especially when family or style names get long (*SemiCondensed ExtraBold Italic*):
- **PostScript Name (`Name ID 6`)** exceeding 29 characters or colliding across static and variable exports.
- **Windows Style Map Family (`Name ID 1`)** exceeding 31 characters.
- **Duplicate Typographic Subfamilies (`Name ID 17`)** or cross-width RIBBI linking conflicts.
- Picking a family name only to discover after release that it already exists in commercial font catalogs or USPTO trademarks.

**TypeName & Linker** computes deterministic naming and linking directly from your active instances, lets you inspect and override everything before touching the font, verifies every written property, and checks family name availability inside the same window.

---

## Features (v3.3)

- **Native RIBBI Visual Grid**: AppKit matrix grouped by width class and Windows family, showing `Regular / Italic / Bold / Bold Italic` slots, character-limit counters (`≤ 31`), and inline error/warning borders.
- **3 Distribution Presets**:
  - **MyFonts / RIBBI**: Abbreviates Windows family names and always writes Name IDs 16 & 17.
  - **Adobe**: Abbreviates only when limits require it; omits IDs 16 & 17 when redundant with IDs 1 & 2.
  - **Google Fonts**: Folds width into the typographic family name, joins multi-word weights (`SemiBold`), and warns on non-standard Google Fonts weight names.
- **5 Synchronized Views**:
  - `Grid`: Visual 4-way RIBBI matrix.
  - `Table`: Editable `weightClass`, `widthClass`, and `Windows family` inspector.
  - `Changes`: Exact diff (`Current → New`) preview before clicking **Apply to Font**.
  - `Checks`: Real-time validation audit covering Name IDs `1, 2, 3, 4, 6, 16, 17`, RIBBI collisions, and variable font setup.
  - `Name Check`: Queries `namecheck.fontdata.com` on demand to display a compact summary (Exact / Similar / Partial counts + USPTO trademark status) and a scrollable table listing every matching font name, source, and designer/foundry. Test alternative family names directly, double-click any match to open its source or Fontdata entry, or click **Set Family** to apply a clean name and recompute all instances. *(Advisory only — absence from Fontdata is not legal clearance.)*
- **Safe Apply, Verify & Revert**: Captures a full snapshot prior to writing, re-reads the font afterwards to verify zero mismatches, and supports one-click **Revert**.
- **Bilingual UI**: Automatically displays in English or Italian based on macOS system language.

---

## Installation

Choose the option that fits your workflow:

### Option A — Glyphs Plugin (Recommended for daily use)
1. Download `TypeName & Linker.glyphsPlugin` (or the release `.zip`).
2. Double-click `TypeName & Linker.glyphsPlugin` to install it in Glyphs, or move it into:
   ```text
   ~/Library/Application Support/Glyphs 4/Plugins/
   ```
   *(or `Glyphs 3/Plugins/`)*
3. Restart Glyphs.
4. Open via **Window → TypeName & Linker**.

### Option B — Standalone Python Script (For customizing or contributing)
1. Download `TypeName & Linker.py`.
2. Drop it into your Glyphs Scripts folder:
   ```text
   ~/Library/Application Support/Glyphs 4/Scripts/
   ```
3. Hold `Option (⌥)` and click **Script → Reload Scripts** in Glyphs.
4. Run via **Script → TypeName & Linker**.

> Both `TypeName & Linker.py` and `TypeName & Linker.glyphsPlugin/Contents/Resources/plugin.py` share the exact same codebase.

---

## Running Tests

The core naming, linking, and Fontdata parser engine (`Engine`, `Style`, `PRESETS`, `check_fontdata_name`) can be tested outside Glyphs with standard Python 3:

```bash
python3 -m unittest discover -s tests -v
```

---

## Contributing

Pull requests, bug reports, and edge-case `.glyphs` naming scenarios are welcome.

1. Fork the repository.
2. Edit `TypeName & Linker.py` (keep `plugin.py` in sync if submitting a plugin change).
3. Add or update unit tests in `tests/test_engine.py`.
4. Submit a pull request.

## License

Released under the [MIT License](LICENSE). Copyright © 2026 Nicola Manzari / UNIO.
