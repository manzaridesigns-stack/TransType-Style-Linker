# encoding: utf-8
# MenuTitle: TypeName & Linker
"""
TypeName & Linker 3.3 -- general plugin & script for Glyphs 3 and 4.

Reads the active instances of the frontmost font, works out RIBBI style linking and the
OpenType names (IDs 1, 2, 3, 6, 16, 17) from the instance names, shows the result as a
grid, a table and a list of checks, writes it back to the instances on request, and
optionally checks family-name availability via the public Fontdata Name Check API.

Layout of this file
    1. Vocabulary      one table of weight / width / slope terms and their abbreviations
    2. Naming helpers  tokenising, fitting names into the 29 / 31 character limits
    3. Engine          Style (one instance), Engine (the family), and Fontdata check
    4. Interface       a custom RIBBI grid, a table, a list of checks
    5. Plugin          menu entry
"""

import functools
import html
import json
import re
import ssl
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, namedtuple

try:
    import objc
    import vanilla
    from AppKit import (
        NSBezierPath, NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName,
        NSLineBreakByTruncatingTail, NSMenuItem, NSMutableParagraphStyle,
        NSParagraphStyleAttributeName, NSRectFill, NSView, NSViewWidthSizable, NSWorkspace,
    )
    from Foundation import NSLocale, NSMakeRect, NSOperationQueue, NSString, NSURL
    from GlyphsApp import GSCustomParameter, Glyphs, WINDOW_MENU
    from GlyphsApp.plugins import GeneralPlugin
    HAVE_GLYPHS = True
except (ImportError, SyntaxError):  # engine can still be imported and tested outside Glyphs
    HAVE_GLYPHS = False
    Glyphs = None
    GSCustomParameter = None
    GeneralPlugin = object

    class objc(object):  # stand-in so the module imports outside Glyphs
        python_method = staticmethod(lambda f: f)

try:
    from PyObjCTools import AppHelper
except ImportError:
    AppHelper = None

try:
    from GlyphsApp import INSTANCETYPEVARIABLE
except ImportError:
    INSTANCETYPEVARIABLE = 1


# ==============================================================================
# 1. VOCABULARY
# ==============================================================================

Term = namedtuple("Term", "kind label aliases value short tiny")

# kind "width" / "weight": value is usWidthClass / usWeightClass.
# kind "slope": italic or oblique.  kind "word": only carries abbreviations.
# `short` is the first abbreviation level, `tiny` the second.
TERMS = [
    Term("width", "Ultra Condensed", ("ultra condensed",), 1, "UltCond", "UCd"),
    Term("width", "Extra Condensed", ("extra condensed",), 2, "ExtCond", "XCd"),
    Term("width", "Semi Condensed", ("semi condensed",), 4, "SemiCond", "SmCd"),
    Term("width", "Condensed", ("condensed", "cond"), 3, "Cond", "Cd"),
    Term("width", "Extra Compressed", ("extra compressed",), 2, "ExtCmpr", "XCp"),
    Term("width", "Compressed", ("compressed",), 3, "Cmpr", "Cp"),
    Term("width", "Compact", ("compact",), 3, "Cmpt", "Cmp"),
    Term("width", "Narrow", ("narrow",), 3, "Narr", "Nr"),
    Term("width", "Semi Expanded", ("semi expanded",), 6, "SemiExp", "SmEx"),
    Term("width", "Expanded", ("expanded",), 7, "Exp", "Ex"),
    Term("width", "Extended", ("extended",), 7, "Ext", "Ex"),
    Term("width", "Wide", ("wide",), 7, "Wide", "Wd"),
    Term("width", "Extra Expanded", ("extra expanded",), 8, "ExtExp", "XEx"),
    Term("width", "Ultra Expanded", ("ultra expanded",), 9, "UltExp", "UEx"),

    Term("weight", "Hairline", ("hairline",), 50, "Hair", "Hl"),
    Term("weight", "Ultra Thin", ("ultra thin",), 100, "UltThin", "UTh"),
    Term("weight", "Extra Thin", ("extra thin",), 100, "ExtThin", "XTh"),
    Term("weight", "Thin", ("thin",), 100, "Thin", "Th"),
    Term("weight", "Ultra Light", ("ultra light",), 200, "UltLt", "ULt"),
    Term("weight", "Extra Light", ("extra light",), 200, "ExtLt", "XLt"),
    Term("weight", "Semi Light", ("semi light",), 350, "SemiLt", "SmLt"),
    Term("weight", "Light", ("light",), 300, "Lt", "Lt"),
    Term("weight", "Regular", ("regular",), 400, "Reg", "Rg"),
    Term("weight", "Normal", ("normal",), 400, "Norm", "Nm"),
    Term("weight", "Book", ("book",), 400, "Bk", "Bk"),
    Term("weight", "Semi Medium", ("semi medium",), 450, "SemiMed", "SmMd"),
    Term("weight", "Medium", ("medium",), 500, "Med", "Md"),
    Term("weight", "Semi Bold", ("semi bold",), 600, "SemiBd", "SmBd"),
    Term("weight", "Demi Bold", ("demi bold",), 600, "DemiBd", "DmBd"),
    Term("weight", "Bold", ("bold",), 700, "Bd", "Bd"),
    Term("weight", "Extra Bold", ("extra bold",), 800, "ExtBd", "XBd"),
    Term("weight", "Ultra Bold", ("ultra bold",), 800, "UltBd", "UBd"),
    Term("weight", "Heavy", ("heavy",), 900, "Hvy", "Hv"),
    Term("weight", "Extra Heavy", ("extra heavy",), 900, "ExtHvy", "XHv"),
    Term("weight", "Ultra Heavy", ("ultra heavy",), 900, "UltHvy", "UHv"),
    Term("weight", "Black", ("black",), 900, "Blk", "Blk"),
    Term("weight", "Extra Black", ("extra black",), 950, "ExtBlk", "XBlk"),
    Term("weight", "Ultra Black", ("ultra black",), 950, "UltBlk", "UBlk"),

    Term("slope", "Italic", ("italic", "ital", "ita"), 0, "It", "It"),
    Term("slope", "Oblique", ("oblique", "obl"), 0, "Obl", "Obl"),
]

# Words that are kept as written but can be shortened when a name is too long.
for _word, _short in [
    ("display", "Disp"), ("headline", "Head"), ("titling", "Titl"), ("subhead", "Subh"),
    ("caption", "Capt"), ("poster", "Post"), ("small caps", "SC"), ("monospace", "Mono"),
    ("monospaced", "Mono"), ("rounded", "Rnd"), ("outline", "Outl"), ("inline", "Inl"),
    ("shadow", "Shad"), ("stencil", "Sten"), ("alternate", "Alt"), ("script", "Scpt"),
    ("grotesk", "Grot"), ("grotesque", "Grot"), ("gothic", "Goth"),
]:
    TERMS.append(Term("word", None, (_word,), None, _short, _short))

BASE_WEIGHTS = ("Regular", "Normal", "Book")
ROLES = ("R", "I", "B", "BI")
ROLE_TITLES = {"R": "Regular", "I": "Italic", "B": "Bold", "BI": "Bold Italic"}
WIN_STYLE = {"R": "regular", "I": "italic", "B": "bold", "BI": "bold italic"}
PS_LIMIT = 29
WIN_LIMIT = 31

# A preset fixes the naming conventions of one destination.
#   abbreviate       "always": Windows family always uses the short forms; "needed": only if too long
#   spelling         "joined": weights always one word (SemiBold); "written": as the instance name spells them
#   width_in_family  the width belongs to the typographic family (ID 16) and the PostScript family
#   omit_redundant   leave out IDs 16/17 when they would repeat IDs 1/2
#   gf_weights       only the nine Google Fonts weight names are accepted
Preset = namedtuple("Preset", "key title abbreviate spelling width_in_family omit_redundant gf_weights note")
PRESETS = [
    Preset("myfonts", "MyFonts / RIBBI", "always", "written", False, False, False,
           "Windows family always abbreviated, IDs 16/17 always written."),
    Preset("adobe", "Adobe", "needed", "written", False, True, False,
           "Abbreviates only what does not fit. IDs 16/17 omitted when equal to 1/2."),
    Preset("google", "Google Fonts", "needed", "joined", True, True, True,
           "Width in the family name, joined style names, the nine standard weights only."),
]
PRESET_BY_KEY = dict((p.key, p) for p in PRESETS)
GF_WEIGHT_LABELS = ("Thin", "Extra Light", "Light", "Regular", "Medium", "Semi Bold", "Bold", "Extra Bold", "Black")


def _key(text):
    return re.sub(r"[\s_-]+", "", text).lower()


_LOOKUP = {}
_PATTERNS = []
for _t in TERMS:
    for _alias in _t.aliases:
        _LOOKUP[_key(_alias)] = _t
        _PATTERNS.append(r"[\s-]?".join(re.escape(w) for w in _alias.split()))
_PATTERNS.sort(key=len, reverse=True)
_TERM_RE = re.compile(r"\b(?:%s)\b" % "|".join(_PATTERNS), re.I)


# ==============================================================================
# 2. NAMING HELPERS
# ==============================================================================

class Token(object):
    """A word of an instance name, optionally backed by a vocabulary term."""
    __slots__ = ("text", "term", "written_joined")

    def __init__(self, text, term=None, written_joined=False):
        self.text = text
        self.term = term
        self.written_joined = written_joined  # the instance name spelled it as one word: SemiBold

    def form(self, level):
        if self.term is None or level == 0:
            return self.text
        return self.term.short if level == 1 else self.term.tiny

    def is_kind(self, *kinds):
        return self.term is not None and self.term.kind in kinds

    def is_regular(self):
        return self.term is not None and self.term.label == "Regular"


def _split_camel(text):
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    text = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return text.replace("_", " ")


def tokenize(name):
    text = _split_camel(name)
    tokens, pos = [], 0
    for m in _TERM_RE.finditer(text):
        tokens += [Token(w) for w in text[pos:m.start()].split()]
        term = _LOOKUP[_key(m.group())]
        label = term.label or m.group()
        joined = " " in label and label.replace(" ", "").lower() in name.lower()
        tokens.append(Token(label, term, joined))
        pos = m.end()
    tokens += [Token(w) for w in text[pos:].split()]
    return tokens


def joined_token(token, mode):
    """Spelling of a weight term. mode "joined": always one word (SemiBold); "written": as the
    instance name spelled it. Widths keep their space either way."""
    if token.is_kind("weight") and " " in token.text and (mode == "joined" or token.written_joined):
        return Token(token.text.replace(" ", ""), token.term, True)
    return token


def display(tokens, mode="written"):
    return " ".join(joined_token(t, mode).text for t in tokens)


def fit(tokens, limit, sep="", head="", clean=None, force=0):
    """Join tokens, abbreviating as few of them as possible (largest saving first), or all of
    them to level `force` when a preset asks for it. Returns (text, fits). Tokens without a
    vocabulary term are never shortened."""
    clean = clean or (lambda s: s)
    levels = [force if t.term is not None else 0 for t in tokens]

    def build():
        return head + sep.join(clean(t.form(lv)) for t, lv in zip(tokens, levels))

    while len(build()) > limit:
        best = None
        for i, t in enumerate(tokens):
            if t.term is None:
                continue
            for nxt in range(levels[i] + 1, 3):
                saving = len(clean(t.form(levels[i]))) - len(clean(t.form(nxt)))
                if saving > 0:
                    if best is None or saving > best[0]:
                        best = (saving, i, nxt)
                    break
        if best is None:
            break
        levels[best[1]] = best[2]
    text = build()
    return text, len(text) <= limit


def _ps_clean(text):
    return re.sub(r"[^A-Za-z0-9]", "", text)


def _unique(name, seen, limit):
    candidate, n = name, 0
    while candidate in seen:
        n += 1
        suffix = str(n)
        candidate = name[:limit - len(suffix)] + suffix
    return candidate


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def get_param(obj, key):
    try:
        return obj.customParameters[key]
    except (KeyError, IndexError, TypeError, AttributeError):
        return None


def _class_from_text(text):
    """Glyphs' own weight / width popups: ignore the defaults, accept names and numbers."""
    if text is None:
        return None, None
    text = str(text).strip()
    if _key(text) in ("", "regular", "medium(normal)"):
        return None, None
    number = _as_int(text)
    if number:
        return number, None
    term = _LOOKUP.get(_key(text))
    if term is not None and term.kind in ("weight", "width"):
        return term.value, term
    return None, None


# ==============================================================================
# 3. ENGINE
# ==============================================================================

class Issue(object):
    def __init__(self, severity, check, styles, message):
        self.severity = severity          # "error" or "warning"
        self.check = check
        self.styles = styles
        self.message = message


class Style(object):
    """One active instance and everything the engine derives for it."""

    def __init__(self, inst, index, trust_existing):
        self.inst = inst
        self.index = index
        self.name = (getattr(inst, "name", "") or "").strip() or "Unnamed"
        self.tokens = tokenize(self.name)
        self.is_variable = getattr(inst, "type", 0) == INSTANCETYPEVARIABLE
        self.italic = any(t.is_kind("slope") for t in self.tokens)

        self.width_term = self._term("width")
        self.weight_term = self._term("weight")
        self.width_class, prop_term = self._resolve(inst, "widthClass", self.width_term, 5, trust_existing)
        self.width_term = self.width_term or prop_term
        self.weight_class, prop_term = self._resolve(inst, "weightClass", self.weight_term, 400, trust_existing)
        self.weight_term = self.weight_term or prop_term
        self.width_label = self.width_term.label if self.width_term else "Normal"

        # filled in by Engine
        self.role = "R"
        self.link = ""
        self.core = True        # belongs to the plain Family / Family + width RIBBI group
        self.anchor = None      # upright style that names the group of a non-core style
        self.win_family = ""
        self.ps_name = ""
        self.sub_name = ""
        self.pref_family = ""       # name ID 16
        self.write_preferred = True  # False when IDs 16/17 would only repeat IDs 1/2
        self.notes = []
        self.current = self._snapshot()

    # --- what is stored now vs. what the engine wants -----------------------

    def _snapshot(self):
        inst = self.inst
        return {
            "weight": _as_int(get_param(inst, "weightClass")),
            "width": _as_int(get_param(inst, "widthClass")),
            "family": get_param(inst, "styleMapFamilyName"),
            "style": get_param(inst, "styleMapStyleName"),
            "sub": get_param(inst, "preferredSubfamilyName"),
            "ps": get_param(inst, "postscriptFontName"),
            "link": getattr(inst, "linkStyle", "") or "",
            "bold": bool(getattr(inst, "isBold", False)),
            "italic": bool(getattr(inst, "isItalic", False)),
        }

    def target(self):
        return {
            "weight": self.weight_class, "width": self.width_class,
            "family": self.win_family, "style": self.win_style,
            "sub": self.sub_name if self.write_preferred else None,
            "ps": self.ps_name, "link": self.link,
            "bold": self.is_bold, "italic": self.is_italic,
        }

    def changes(self):
        """[(field, current, new)] for every value the next Apply would change."""
        out = []
        for field, new in self.target().items():
            old = self.current[field]
            if old != new and not (old in (None, "") and new in (None, "")):
                out.append((field, old, new))
        return out

    def _term(self, kind):
        return next((t.term for t in self.tokens if t.is_kind(kind)), None)

    @staticmethod
    def _resolve(inst, key, term, default, trust_existing):
        if trust_existing:
            number = _as_int(get_param(inst, key))
            if number:
                return number, None
        number, prop_term = _class_from_text(getattr(inst, key, None))
        if number and term is None:
            return number, prop_term
        if term is not None:
            return term.value, None
        return default, None

    # --- derived text --------------------------------------------------------

    @property
    def is_base_weight(self):
        if self.weight_term is None:
            return abs(self.weight_class - 400) < 100
        return self.weight_term.label in BASE_WEIGHTS

    @property
    def base_key(self):
        """Identity of the upright design this style belongs to, ignoring slope and width."""
        return tuple(_key(t.text) for t in self.base_tokens)

    @property
    def base_tokens(self):
        return [t for t in self.tokens if not t.is_kind("slope", "width") and not t.is_regular()]

    def style_tokens(self):
        tokens = [t for t in self.tokens if not t.is_regular()]
        return tokens or [Token("Regular", _LOOKUP["regular"])]

    @property
    def role_title(self):
        return "Variable" if self.is_variable else ROLE_TITLES[self.role]

    @property
    def is_bold(self):
        return self.role in ("B", "BI")

    @property
    def is_italic(self):
        return self.role in ("I", "BI")

    @property
    def win_style(self):
        return WIN_STYLE[self.role]


class Engine(object):
    def __init__(self, font, preset=None, trust_existing=True):
        self.font = font
        self.preset = preset or PRESETS[0]
        self.family = (font.familyName or "").strip() or "Untitled"
        self.ps_family = re.sub(r"[^A-Za-z0-9]", "", self.family) or "Family"
        self.undo = None
        self.styles, self.variable, self.skipped = [], [], 0
        for inst in font.instances:
            if not getattr(inst, "active", True):
                self.skipped += 1
                continue
            style = Style(inst, len(self.styles) + len(self.variable), trust_existing)
            (self.variable if style.is_variable else self.styles).append(style)
        self.relink()

    @property
    def all(self):
        return self.styles + self.variable

    # --- linking and naming --------------------------------------------------

    def relink(self):
        groups = OrderedDict()
        for s in self.styles:
            groups.setdefault(s.width_label, []).append(s)
        for members in groups.values():
            self._link_group(members)
        for s in self.variable:
            self._variable_defaults(s)
        for s in self.all:
            s.win_family = self._win_family(s)
        self._finalise_names()

    def _link_group(self, members):
        uprights = [s for s in members if not s.italic]
        reg = min(uprights, key=lambda s: (not s.is_base_weight, abs(s.weight_class - 400), s.index)) if uprights else None
        bold = next((s for s in uprights if s is not reg and s.weight_class == 700), None) if reg else None
        partners = {}
        for s in uprights:
            partners.setdefault(s.base_key, s)

        for s in uprights:
            s.anchor = s
            s.core = s is reg or s is bold
            s.role = "B" if s is bold else "R"
            s.link = reg.name if s is bold else ""

        for s in members:
            if not s.italic:
                continue
            partner = partners.get(s.base_key)
            if partner is None and not s.base_key and reg:
                partner = reg
            s.anchor = partner or s
            if partner is reg and reg:
                s.role, s.link, s.core = "I", reg.name, True
            elif partner is bold and bold:
                s.role, s.link, s.core = "BI", reg.name, True
            elif partner:
                s.role, s.link, s.core = "I", partner.name, False
            else:
                s.role, s.link, s.core = "I", "", False
                s.notes.append("orphan")

    def _variable_defaults(self, s):
        s.role = "I" if s.italic else "R"
        s.link, s.core, s.anchor = "", True, s
        s.weight_class, s.width_class = 400, 5

    def _win_family(self, s):
        if s.is_variable:
            return "%s VF" % self.family
        parts = [Token(w) for w in self.family.split()]
        if s.width_term:
            parts.append(Token(s.width_label, s.width_term))
        if not s.core:
            parts += [joined_token(t, self.preset.spelling) for t in (s.anchor or s).base_tokens]
        seen, unique = set(), []
        for t in parts:
            if _key(t.text) not in seen:
                seen.add(_key(t.text))
                unique.append(t)
        force = 1 if self.preset.abbreviate == "always" else 0
        text, _ = fit(unique, WIN_LIMIT, sep=" ", force=force)
        return text

    def family_with_width(self, s):
        """Family name, plus the width when the preset keeps the width in the family."""
        if not (self.preset.width_in_family and s.width_term):
            return self.family
        if _key(s.width_label) in _key(self.family):
            return self.family
        return "%s %s" % (self.family, s.width_label)

    def _finalise_names(self):
        preset = self.preset
        seen = set()
        for s in self.all:
            s.notes = [n for n in s.notes if n == "orphan"]
            if s.is_variable:
                s.pref_family = self.family
                s.sub_name = "Variable Italic" if s.italic else "Variable"
                s.write_preferred = True
                base = "%sVF%s" % (self.ps_family, "-Italic" if s.italic else "")
            else:
                s.pref_family = self.family_with_width(s)
                tokens = s.style_tokens()
                if s.pref_family != self.family:
                    tokens = [t for t in tokens if not t.is_kind("width")] or [Token("Regular", _LOOKUP["regular"])]
                s.sub_name = display(tokens, preset.spelling)
                s.write_preferred = not (preset.omit_redundant and s.win_family == s.pref_family
                                         and s.sub_name == ROLE_TITLES[s.role])
                head = (re.sub(r"[^A-Za-z0-9]", "", s.pref_family) or "Family") + "-"
                base, fits = fit(tokens, PS_LIMIT, head=head, clean=_ps_clean)
                if not fits:
                    s.notes.append("truncated")
            base = base[:PS_LIMIT]
            s.ps_name = _unique(base, seen, PS_LIMIT)
            if s.ps_name != base:
                s.notes.append("renumbered")
            seen.add(s.ps_name)

    # --- manual edits --------------------------------------------------------

    def set_role(self, s, role):
        if s.is_variable or role not in ROLES:
            return
        s.role = role
        group = [x for x in self.styles if x.width_label == s.width_label and not x.italic]
        reg = min(group, key=lambda x: (not x.is_base_weight, abs(x.weight_class - 400), x.index)) if group else None
        if role == "R":
            s.link, s.core = "", False
        elif reg and reg is not s:
            s.link, s.core = reg.name, True
        s.win_family = self._win_family(s)
        s.notes = [n for n in s.notes if n != "orphan"]
        self._finalise_names()

    # --- grid model ----------------------------------------------------------

    def matrix(self):
        sections = []
        groups = OrderedDict()
        for s in self.styles:
            groups.setdefault(s.width_label, []).append(s)
        if self.variable:
            groups["Variable"] = self.variable
        for title, members in groups.items():
            rows = OrderedDict()
            for s in sorted(members, key=lambda x: ((x.anchor or x).weight_class, x.index)):
                row = rows.setdefault(s.win_family.lower(), {"family": s.win_family, "cells": OrderedDict((r, []) for r in ROLES)})
                row["cells"][s.role].append(s)
            sections.append({"title": title, "rows": list(rows.values())})
        return sections

    # --- checks --------------------------------------------------------------

    def audit(self):
        issues = []
        allstyles = self.all

        for s in allstyles:
            if "truncated" in s.notes:
                issues.append(Issue("warning", "PostScript name", [s], "'%s' had to be cut to %d characters." % (s.ps_name, PS_LIMIT)))
            if "renumbered" in s.notes:
                issues.append(Issue("warning", "PostScript name", [s], "Name was already taken; '%s' got a numeric suffix." % s.ps_name))
            if len(s.win_family) > WIN_LIMIT:
                issues.append(Issue("error", "Windows family", [s], "'%s' is %d characters (max %d)." % (s.win_family, len(s.win_family), WIN_LIMIT)))
            if not 1 <= s.weight_class <= 1000:
                issues.append(Issue("error", "Weight class", [s], "%d is outside 1-1000." % s.weight_class))
            if not 1 <= s.width_class <= 9:
                issues.append(Issue("error", "Width class", [s], "%d is outside 1-9." % s.width_class))
            if "orphan" in s.notes:
                issues.append(Issue("warning", "Style link", [s], "Italic has no upright partner; it stands alone."))

        by_sub = OrderedDict()
        for s in allstyles:
            by_sub.setdefault((s.pref_family.lower(), s.sub_name), []).append(s)
        for (_, sub), group in by_sub.items():
            if len(group) > 1:
                issues.append(Issue("error", "Style name (ID 17)", group, "'%s' is used by %d instances." % (sub, len(group))))

        if self.preset.gf_weights:
            for s in self.styles:
                label = s.weight_term.label if s.weight_term else "Regular"
                if label not in GF_WEIGHT_LABELS:
                    issues.append(Issue("warning", "Google Fonts weight", [s],
                                        "'%s' is not one of the nine standard weights." % label))

        by_slot = OrderedDict()
        for s in self.styles:
            by_slot.setdefault((s.win_family.lower(), s.win_style), []).append(s)
        for (fam, style), group in by_slot.items():
            if len(group) > 1:
                issues.append(Issue("error", "Style grouping", group, "%d instances share '%s' as %s." % (len(group), group[0].win_family, style)))

        names = {s.name.lower(): s for s in self.styles}
        for s in self.styles:
            if not s.link:
                continue
            target = names.get(s.link.lower())
            if target is None:
                issues.append(Issue("error", "Style link", [s], "Linked style '%s' does not exist." % s.link))
            elif target is s:
                issues.append(Issue("error", "Style link", [s], "Links to itself."))
            elif target.width_label != s.width_label:
                issues.append(Issue("warning", "Style link", [s], "Linked across widths to '%s'." % target.name))
            elif target.italic:
                issues.append(Issue("warning", "Style link", [s], "Linked to an italic, '%s'." % target.name))

        for s in self.variable:
            if not s.ps_name:
                issues.append(Issue("error", "Variable font", [s], "No PostScript name."))
        return issues

    @staticmethod
    def severity_by_style(issues):
        result = {}
        for issue in issues:
            for s in issue.styles:
                if issue.severity == "error" or s not in result:
                    result[s] = issue.severity
        return result

    # --- writing back --------------------------------------------------------

    def apply(self):
        """Write names and links to the instances. Returns a list of problems."""
        problems = []
        font = self.font
        version = "%d.%03d" % (getattr(font, "versionMajor", 1), getattr(font, "versionMinor", 0))
        vendor = get_param(font, "vendorID") or "UKWN"
        self.undo = self._capture()
        font.disableUpdateInterface()
        try:
            _delete_param(font, "Has WWS Names")
            self._set_variable_origin()
            for s in self.styles:
                self._write_static(s, version, vendor, problems)
            for s in self.variable:
                self._write_variable(s, version, vendor, problems)
        finally:
            font.enableUpdateInterface()
        return problems

    # --- revert and verify ---------------------------------------------------

    def _capture(self):
        """Everything Apply may overwrite, so it can be put back."""
        captured = {"font": dict((k, get_param(self.font, k)) for k in FONT_PARAMS), "styles": []}
        for s in self.all:
            inst = s.inst
            captured["styles"].append((s.inst, s.name, {
                "params": dict((k, get_param(inst, k)) for k in VARIABLE_PARAMS),
                "names": [p.value for p in inst.customParameters
                          if getattr(p, "name", "") == "Name Table Entry" and _name_id(p.value) in MANAGED_NAME_IDS],
                "props": dict((a, getattr(inst, a, None)) for a in ("linkStyle", "isBold", "isItalic")),
            }))
        return captured

    def restore(self, captured):
        """Put back what _capture() recorded. Returns a list of problems."""
        problems = []
        font = self.font
        font.disableUpdateInterface()
        try:
            for key, value in captured["font"].items():
                _delete_param(font, key)
                if value is not None:
                    font.customParameters[key] = value
            for inst, name, cap in captured["styles"]:
                for key in VARIABLE_PARAMS:
                    _delete_param(inst, key)
                    if cap["params"][key] is not None:
                        inst.customParameters[key] = cap["params"][key]
                _remove_name_entries(inst, MANAGED_NAME_IDS)
                for value in cap["names"]:
                    inst.customParameters.append(GSCustomParameter("Name Table Entry", value))
                for attr, value in cap["props"].items():
                    if value is not None:
                        _try_set(inst, attr, value, name, problems)
        finally:
            font.enableUpdateInterface()
        return problems

    def verify(self):
        """Re-read the font and compare with what was meant to be written.
        Returns [(style, field, expected, stored)]; empty means everything is as computed."""
        fresh = Engine(self.font, self.preset, trust_existing=True)
        stored = dict((s.name, s) for s in fresh.all)
        bad = []
        for s in self.all:
            f = stored.get(s.name)
            if f is None:
                bad.append((s.name, "instance", s.name, None))
                continue
            for field, expected in s.target().items():
                got = f.current[field]
                if got != expected and not (got in (None, "") and expected in (None, "")):
                    bad.append((s.name, field, expected, got))
        return bad

    def _set_variable_origin(self):
        if not self.variable or get_param(self.font, "Variable Font Origin"):
            return
        masters = list(self.font.masters)
        if not masters:
            return
        def rank(m):
            term = next((t.term for t in tokenize(m.name or "") if t.is_kind("weight")), None)
            return (term is None or term.label not in BASE_WEIGHTS)
        self.font.customParameters["Variable Font Origin"] = min(masters, key=rank).id

    def _write_static(self, s, version, vendor, problems):
        inst = s.inst
        for key in STATIC_PARAMS:
            _delete_param(inst, key)
        inst.customParameters["weightClass"] = int(s.weight_class)
        inst.customParameters["widthClass"] = int(s.width_class)
        inst.customParameters["styleMapFamilyName"] = s.win_family
        inst.customParameters["styleMapStyleName"] = s.win_style
        if s.write_preferred:
            inst.customParameters["preferredFamilyName"] = s.pref_family
            inst.customParameters["preferredSubfamilyName"] = s.sub_name
        inst.customParameters["postscriptFontName"] = s.ps_name
        inst.customParameters["fileName"] = s.ps_name
        for attr, value in (("linkStyle", s.link), ("isBold", s.is_bold), ("isItalic", s.is_italic)):
            _try_set(inst, attr, value, s, problems)
        _replace_name_entries(inst, {
            6: s.ps_name,
            3: "%s;%s;%s" % (version, vendor, s.ps_name),
        })

    def _write_variable(self, s, version, vendor, problems):
        inst = s.inst
        for key in VARIABLE_PARAMS:
            _delete_param(inst, key)
        vf_family = "%s Variable" % self.family
        mac_style = "Italic" if s.italic else "Regular"
        inst.customParameters["weightClass"] = 400
        inst.customParameters["widthClass"] = 5
        inst.customParameters["preferredFamilyName"] = self.family
        inst.customParameters["preferredSubfamilyName"] = s.sub_name
        inst.customParameters["postscriptFontName"] = s.ps_name
        inst.customParameters["variablePostscriptFontName"] = s.ps_name
        inst.customParameters["Variable Font Family Name"] = vf_family
        inst.customParameters["Variable Font File Name"] = s.ps_name
        inst.customParameters["styleMapFamilyName"] = s.win_family
        inst.customParameters["styleMapStyleName"] = s.win_style
        inst.customParameters["fileName"] = s.ps_name
        for attr, value in (("linkStyle", ""), ("isBold", False), ("isItalic", s.italic)):
            _try_set(inst, attr, value, s, problems)
        _replace_name_entries(inst, {
            1: vf_family,
            2: mac_style,
            3: "%s;%s;%s" % (version, vendor, s.ps_name),
            4: vf_family if mac_style == "Regular" else "%s %s" % (vf_family, mac_style),
            6: s.ps_name,
            16: self.family,
            17: s.sub_name,
        })


STATIC_PARAMS = ("weightClass", "widthClass", "styleMapFamilyName", "styleMapStyleName",
                 "preferredFamilyName", "preferredSubfamilyName", "postscriptFontName", "fileName")
VARIABLE_PARAMS = STATIC_PARAMS + ("variablePostscriptFontName", "Variable Font Family Name",
                                   "Variable Font File Name")


def _delete_param(obj, key):
    if get_param(obj, key) is not None:
        del obj.customParameters[key]


def _try_set(inst, attr, value, style, problems):
    try:
        setattr(inst, attr, value)
    except (AttributeError, TypeError, ValueError):
        label = getattr(style, "name", style)
        problems.append("%s: '%s' could not be set" % (label, attr))


MANAGED_NAME_IDS = (1, 2, 3, 4, 6, 16, 17)
FONT_PARAMS = ("Has WWS Names", "Variable Font Origin")


def _name_id(value):
    match = re.match(r"\s*(\d+)", str(value))
    return int(match.group(1)) if match else None


def _remove_name_entries(inst, ids):
    for p in list(inst.customParameters):
        if getattr(p, "name", "") == "Name Table Entry" and _name_id(getattr(p, "value", "")) in ids:
            inst.customParameters.remove(p)


def _replace_name_entries(inst, entries):
    """Replace only the Name Table Entry parameters for the given IDs; leave the others alone."""
    _remove_name_entries(inst, entries)
    for name_id, text in entries.items():
        inst.customParameters.append(GSCustomParameter("Name Table Entry", "%d;%s" % (name_id, text)))


FONTDATA_API_URL = "https://namecheck.fontdata.com/api/"
FONTDATA_WEB_URL = "https://namecheck.fontdata.com/"
FONTDATA_USER_AGENT = "TypeNameAndLinker/3.3 (Glyphs Plugin)"


def _ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _parse_fontdata_html(raw_html, base_query=""):
    """Extract named Exact, Similar, Partial, and USPTO Trademark entries from Fontdata HTML."""
    m = re.search(r"<h2[^>]*>\s*Results for[^<]*</h2>(.*?)</div>\s*</div>", raw_html, re.S | re.I)
    if not m:
        return {"trademark_detail": "", "matches": [], "partial_total": 0}
    block = re.sub(r"<p class=\"lead[^\"]*\">.*$", "", m.group(1), flags=re.S | re.I)
    parts = re.split(r"<h3[^>]*>(.*?)</h3>", block, flags=re.S | re.I)

    sections = [("exact", parts[0])]
    partial_total = 0
    for i in range(1, len(parts), 2):
        hdr = re.sub(r"<[^>]+>", " ", parts[i]).strip().lower()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        if "united states patent and trademark" in hdr:
            sections.append(("uspto", body))
        elif "trademark" in hdr:
            sections.append(("trademark", body))
        elif "similar" in hdr:
            sections.append(("similar", body))
        elif "partial" in hdr:
            tot_m = re.search(r"(\d+)\s+total", hdr)
            if tot_m:
                partial_total = int(tot_m.group(1))
            sections.append(("partial", body))

    def clean_text(s):
        return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()

    trademark_detail = ""
    raw_exact, raw_similar, raw_partial, raw_tm = [], [], [], []
    seen_tm = set()

    for kind, body in sections:
        if kind == "trademark":
            for pm in re.finditer(r"<p[^>]*>(.*?)</p>", body, re.S | re.I):
                txt = clean_text(pm.group(1))
                if "registered as trademark" in txt.lower():
                    trademark_detail = trademark_detail or txt
                    if txt not in seen_tm:
                        seen_tm.add(txt)
                        raw_tm.append({
                            "kind": "Trademark",
                            "name": base_query,
                            "source": "USPTO",
                            "detail": txt,
                            "url": FONTDATA_WEB_URL + "?" + urllib.parse.urlencode({"q": base_query}),
                        })
            body = re.sub(r"<p[^>]*>[^<]*registered as trademark.*?</p>", "", body, flags=re.S | re.I)
            kind = "exact"

        if kind == "uspto":
            for pm in re.finditer(r"<p[^>]*>(.*?)</p>", body, re.S | re.I):
                txt = clean_text(pm.group(1))
                if txt and txt not in seen_tm:
                    seen_tm.add(txt)
                    raw_tm.append({
                        "kind": "Trademark",
                        "name": base_query,
                        "source": "USPTO",
                        "detail": txt,
                        "url": FONTDATA_WEB_URL + "?" + urllib.parse.urlencode({"q": base_query}),
                    })
            continue

        if kind == "similar":
            for pm in re.finditer(r"<p[^>]*>(.*?)</p>", body, re.S | re.I):
                for nm in clean_text(pm.group(1)).split(","):
                    nm = nm.strip()
                    if nm:
                        raw_similar.append({
                            "kind": "Similar",
                            "name": nm,
                            "source": "Fontdata",
                            "detail": "Similar typeface name",
                            "url": FONTDATA_WEB_URL + "?" + urllib.parse.urlencode({"q": nm}),
                        })
            continue

        if kind in ("exact", "partial"):
            target = raw_exact if kind == "exact" else raw_partial
            label = "Exact" if kind == "exact" else "Partial"
            for pm in re.finditer(r"<p[^>]*>(.*?)</p>", body, re.S | re.I):
                p_html = pm.group(1)
                if "»" not in p_html or "«" not in p_html:
                    continue
                p_clean = re.sub(r"<a[^>]*class=\"flag-link[^\"]*\"[^>]*>.*?</a>", "", p_html, flags=re.S | re.I)
                det_m = re.search(r"<span[^>]*class=\"text-muted\"[^>]*>(.*?)</span>", p_clean, re.S | re.I)
                detail = clean_text(det_m.group(1)) if det_m else ""
                head_html = p_clean[:det_m.start()] if det_m else p_clean
                link_m = re.search(r"»\s*<a[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>\s*«", head_html, re.S | re.I)
                if link_m:
                    url = html.unescape(link_m.group(1))
                    name = clean_text(link_m.group(2))
                else:
                    nm_m = re.search(r"»(.*?)«", head_html, re.S | re.I)
                    name = clean_text(nm_m.group(1)) if nm_m else ""
                    url = FONTDATA_WEB_URL + "?" + urllib.parse.urlencode({"q": name or base_query})
                src = clean_text(re.sub(r"».*?«", "", head_html, flags=re.S))
                src = re.sub(r"\s+(lists|mentions|entitled)$", "", src, flags=re.I).strip()
                src = re.sub(r"\s*\(legacy, now part of Monotype\)", "", src, flags=re.I).strip()
                if re.match(r"^A free font", src, re.I):
                    src = "Free font"
                elif re.match(r"^The Encyclopaedia", src, re.I):
                    src = "Encyclopaedia of Type Faces"
                target.append({
                    "kind": label,
                    "name": name,
                    "source": src or "Fontdata",
                    "detail": detail or "—",
                    "url": url,
                })

    if raw_exact:
        raw_similar = [r for r in raw_similar if r["name"].lower() != base_query.lower()]

    matches = raw_tm + raw_exact + raw_similar + raw_partial
    return {
        "trademark_detail": trademark_detail,
        "matches": matches,
        "exact_rows": len(raw_exact),
        "similar_rows": len(raw_similar),
        "partial_rows": partial_total or len(raw_partial),
    }


def check_fontdata_name(family_name, timeout=6.0):
    """Query namecheck.fontdata.com API + search results for matching names and USPTO trademarks."""
    query = (family_name or "").strip()
    if not query:
        raise ValueError("Empty family name.")
    qs = urllib.parse.urlencode({"q": query})
    ctx = _ssl_context()
    headers = {"User-Agent": FONTDATA_USER_AGENT, "Accept": "application/json"}
    req = urllib.request.Request(FONTDATA_API_URL + "?" + qs, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if isinstance(payload, dict) and payload.get("error"):
        msg = payload["error"].get("message") if isinstance(payload["error"], dict) else str(payload["error"])
        raise RuntimeError(msg or "Fontdata API error")

    data = payload.get("data") or {}
    conf_raw = data.get("confidence") or {}
    confidence = dict((k, int(conf_raw.get(k, 0) or 0)) for k in ("1.0", "0.9", "0.8", "0.5", "0.4", "0.3"))
    api_exact = confidence["1.0"]
    api_similar = confidence["0.9"] + confidence["0.8"]
    trademark = data.get("trademark") or False

    parsed = {"trademark_detail": "", "matches": [], "exact_rows": 0, "similar_rows": 0, "partial_rows": 0}
    try:
        web_req = urllib.request.Request(
            FONTDATA_WEB_URL + "?" + qs,
            headers={"User-Agent": FONTDATA_USER_AGENT, "Accept": "text/html"},
        )
        with urllib.request.urlopen(web_req, timeout=timeout, context=ctx) as web_resp:
            parsed = _parse_fontdata_html(web_resp.read().decode("utf-8", errors="replace"), query)
    except Exception:
        pass

    exact = parsed["exact_rows"] if parsed["matches"] else api_exact
    similar = parsed["similar_rows"] if parsed["matches"] else api_similar
    partial = parsed["partial_rows"]
    return {
        "query": data.get("query") or query,
        "exact": exact,
        "similar": similar,
        "partial": partial,
        "confidence": confidence,
        "trademark": trademark,
        "trademark_detail": parsed["trademark_detail"],
        "matches": parsed["matches"],
        "url": FONTDATA_WEB_URL + "?" + qs,
    }


# ==============================================================================
# 4. INTERFACE
# ==============================================================================

if HAVE_GLYPHS:

    PAD = 20
    LABEL_W = 175
    GAP = 8
    ROW_H = 50
    SECTION_H = 34
    CELL_H = 42

    def _accent():
        if hasattr(NSColor, "controlAccentColor"):
            return NSColor.controlAccentColor()
        return NSColor.selectedControlColor()

    def _draw_text(text, x, y, w, h, size=12, color=None, semibold=False):
        para = NSMutableParagraphStyle.alloc().init()
        para.setLineBreakMode_(NSLineBreakByTruncatingTail)
        weight = 0.3 if semibold else 0.0
        attrs = {
            NSFontAttributeName: NSFont.systemFontOfSize_weight_(size, weight),
            NSForegroundColorAttributeName: color or NSColor.labelColor(),
            NSParagraphStyleAttributeName: para,
        }
        NSString.stringWithString_(text).drawInRect_withAttributes_(NSMakeRect(x, y, w, h), attrs)

    class StyleGridView(NSView):
        """RIBBI grid: one block per width, one row per Windows family, four slots per row."""

        def initWithFrame_(self, frame):
            self = objc.super(StyleGridView, self).initWithFrame_(frame)
            if self is None:
                return None
            self.sections = []
            self.selected = None
            self.severity = {}
            self.on_select = None
            self._hits = []
            self.setAutoresizingMask_(NSViewWidthSizable)
            return self

        def isFlipped(self):
            return True

        @objc.python_method
        def _clip_width(self):
            sv = self.enclosingScrollView()
            if sv is not None:
                return max(480.0, sv.contentSize().width)
            return max(480.0, self.frame().size.width)

        def resizeWithOldSuperviewSize_(self, oldSize):
            self.setFrameSize_((self._clip_width(), self.frame().size.height))
            self.setNeedsDisplay_(True)

        @objc.python_method
        def set_data(self, sections, selected, severity):
            self.sections, self.selected, self.severity = sections, selected, severity
            rows = sum(len(s["rows"]) for s in sections)
            height = PAD * 2 + len(sections) * SECTION_H + rows * ROW_H
            self.setFrameSize_((self._clip_width(), max(height, 200)))
            self.setNeedsDisplay_(True)

        def drawRect_(self, dirty):
            NSColor.textBackgroundColor().setFill()
            NSRectFill(dirty)
            self._hits = []
            width = self.bounds().size.width
            cells_x = PAD + LABEL_W
            cell_w = max(60.0, (width - cells_x - PAD - GAP * 3) / 4.0)
            y = float(PAD)
            for section in self.sections:
                _draw_text(section["title"], PAD, y + 6, LABEL_W, 18, 13, None, True)
                for i, role in enumerate(ROLES):
                    x = cells_x + i * (cell_w + GAP)
                    _draw_text(ROLE_TITLES[role], x, y + 9, cell_w, 14, 10, NSColor.secondaryLabelColor())
                y += SECTION_H
                for row in section["rows"]:
                    count = len(row["family"])
                    over = count > WIN_LIMIT
                    _draw_text(row["family"], PAD, y + 5, LABEL_W - 10, 16, 12)
                    _draw_text("%d / %d" % (count, WIN_LIMIT), PAD, y + 22, LABEL_W - 10, 14, 10,
                               NSColor.systemRedColor() if over else NSColor.tertiaryLabelColor())
                    for i, role in enumerate(ROLES):
                        x = cells_x + i * (cell_w + GAP)
                        self._draw_cell(x, y, cell_w, row["cells"][role])
                    y += ROW_H

        @objc.python_method
        def _draw_cell(self, x, y, w, styles):
            rect = NSMakeRect(x, y, w, CELL_H)
            path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, 6, 6)
            if not styles:
                NSColor.tertiaryLabelColor().setStroke()
                path.setLineWidth_(1.0)
                path.setLineDash_count_phase_([3.0, 3.0], 2, 0.0)
                path.stroke()
                return
            s = self.selected if self.selected in styles else styles[0]
            if s is self.selected:
                _accent().colorWithAlphaComponent_(0.16).setFill()
            else:
                NSColor.labelColor().colorWithAlphaComponent_(0.05).setFill()
            path.fill()
            severity = self.severity.get(s)
            if s is self.selected:
                _accent().setStroke()
                path.setLineWidth_(2.0)
            elif severity == "error":
                NSColor.systemRedColor().setStroke()
                path.setLineWidth_(1.5)
            elif severity == "warning":
                NSColor.systemOrangeColor().setStroke()
                path.setLineWidth_(1.5)
            else:
                NSColor.separatorColor().setStroke()
                path.setLineWidth_(1.0)
            path.stroke()
            _draw_text(s.name, x + 10, y + 6, w - 20, 16, 12)
            detail = "%d  %s" % (s.weight_class, s.ps_name)
            _draw_text(detail, x + 10, y + 23, w - 20, 14, 10, NSColor.secondaryLabelColor())
            if len(styles) > 1:
                _draw_text("+%d" % (len(styles) - 1), x + w - 30, y + 6, 22, 14, 10, NSColor.systemRedColor())
            self._hits.append((x, y, w, CELL_H, styles))

        def mouseDown_(self, event):
            point = self.convertPoint_fromView_(event.locationInWindow(), None)
            pick = None
            for x, y, w, h, styles in self._hits:
                if x <= point.x <= x + w and y <= point.y <= y + h:
                    if self.selected in styles:
                        pick = styles[(styles.index(self.selected) + 1) % len(styles)]
                    else:
                        pick = styles[0]
                    break
            if self.on_select:
                self.on_select(pick)

    # --- language ---------------------------------------------------------------

    IT = {
        "Grid": "Griglia", "Table": "Tabella", "Changes": "Modifiche", "Checks": "Controlli",
        "Style": "Stile", "Role": "Ruolo", "Linked to": "Collegato a", "Windows family": "Famiglia Windows",
        "Weight": "Peso", "Width": "Larghezza",
        "Field": "Campo", "Current": "Attuale", "New": "Nuovo", "Check": "Controllo", "Detail": "Dettaglio",
        "Re-detect": "Rileva", "Revert": "Ripristina", "Apply to Font": "Applica al font",
        "No style selected": "Nessuno stile selezionato", "No issues": "Nessun problema",
        "Regular": "Regular", "Italic": "Italic", "Bold": "Bold", "Bold Italic": "Bold Italic", "Variable": "Variabile",
        "%d static": "%d statici", "%d variable": "%d variabili", "%d inactive skipped": "%d disattivati ignorati",
        "%d will change": "%d da modificare", "Nothing to change": "Nulla da modificare",
        "1 error": "1 errore", "%d errors": "%d errori", "1 warning": "1 avviso", "%d warnings": "%d avvisi",
        "All checks": "Tutti i controlli", "Nothing to fix.": "Niente da correggere.",
        "Preset": "Preset",
        "%s is now %s.": "%s è ora %s.",
        "Recomputed from the instance names.": "Ricalcolato dai nomi delle istanze.",
        "Wrote %d instances.": "Scritte %d istanze.", "Wrote 1 instance.": "Scritta 1 istanza.",
        "Verified against the font.": "Verificato sul font.",
        "Verification found %d differences (see Macro Window).": "La verifica ha trovato %d differenze (vedi Finestra Macro).",
        "%d properties not supported by this Glyphs version (see Macro Window).":
            "%d proprietà non supportate da questa versione di Glyphs (vedi Finestra Macro).",
        "Reverted to the state before the last Apply.": "Ripristinato lo stato precedente all'ultimo Applica.",
        "This font is no longer open.": "Questo font non è più aperto.",
        "Something went wrong. Details are in the Macro Window.": "Qualcosa è andato storto. Dettagli nella Finestra Macro.",
        "Weight class": "Classe di peso", "Width class": "Classe di larghezza", "Windows style": "Stile Windows",
        "Typographic style": "Stile tipografico", "Linked style": "Stile collegato",
        "Bold flag": "Flag Bold", "Italic flag": "Flag Italic", "yes": "sì", "no": "no",
        "Style link": "Collegamento stile", "Style grouping": "Raggruppamento stili", "PostScript name": "Nome PostScript",
        "Style name (ID 17)": "Nome stile (ID 17)", "Variable font": "Font variabile",
        "Google Fonts weight": "Peso Google Fonts",
        "Open a font first.": "Apri prima un font.",
        "MyFonts / RIBBI": "MyFonts / RIBBI",
        "Windows family always abbreviated, IDs 16/17 always written.":
            "Famiglia Windows sempre abbreviata, ID 16/17 sempre scritti.",
        "Abbreviates only what does not fit. IDs 16/17 omitted when equal to 1/2.":
            "Abbrevia solo ciò che non entra. ID 16/17 omessi se uguali a 1/2.",
        "Width in the family name, joined style names, the nine standard weights only.":
            "Larghezza nel nome della famiglia, stili uniti, solo i nove pesi standard.",
        "Name Check": "Verifica nome",
        "Check": "Verifica",
        "Open Fontdata": "Apri Fontdata",
        "Set Family": "Imposta famiglia",
        "Checking '%s' on Fontdata…": "Controllo di «%s» su Fontdata…",
        "Fontdata check failed: %s": "Controllo Fontdata non riuscito: %s",
        "Could not reach namecheck.fontdata.com": "Impossibile contattare namecheck.fontdata.com",
        "Name availability": "Disponibilità nome",
        "No matches on Fontdata (not legal clearance). Double-click to open.":
            "Nessuna corrispondenza su Fontdata (non è una verifica legale). Doppio clic per aprire.",
        "%d exact, %d similar, %d partial": "%d esatti, %d simili, %d parziali",
        "Fontdata: %d partial": "Fontdata: %d parziali",
        "USPTO trademark: %s": "Marchio USPTO: %s",
        "Double-click to open.": "Doppio clic per aprire.",
        "Fontdata (%s): %s": "Fontdata (%s): %s",
        "Fontdata: not checked": "Fontdata: non verificato",
        "Fontdata: checking…": "Fontdata: verifica…",
        "Fontdata: check failed": "Fontdata: errore",
        "Fontdata: no matches": "Fontdata: nessuna corrispondenza",
        "Fontdata: %d exact": "Fontdata: %d esatti",
        "Fontdata: %d similar": "Fontdata: %d simili",
        "Fontdata: USPTO trademark": "Fontdata: marchio USPTO",
        "Trademark": "Marchio",
        "Font family name…": "Nome famiglia font…",
        "Fontdata Name & Trademark Check": "Verifica nome e marchio su Fontdata",
        "Click Check to query '%s' on namecheck.fontdata.com.":
            "Clicca Verifica per controllare «%s» su namecheck.fontdata.com.",
        "Querying MyFonts, Adobe Fonts, Google Fonts, historical catalogs, and USPTO trademarks.":
            "Interrogazione di MyFonts, Adobe Fonts, Google Fonts, cataloghi storici e marchi USPTO.",
        "Potential name conflict for '%s'": "Possibile conflitto per «%s»",
        "Similar typeface names found for '%s'": "Nomi simili trovati per «%s»",
        "No matches found for '%s'": "Nessuna corrispondenza per «%s»",
        "Exact": "Esatto",
        "Similar": "Simile",
        "Partial": "Parziale",
        "Match": "Tipo",
        "Font Name": "Nome font",
        "Source": "Fonte",
        "Designer / Foundry": "Designer / Fonderia",
        "Similar typeface name": "Nome simile",
        "Exact: %d · Similar: %d · Partial: %d": "Esatti: %d · Simili: %d · Parziali: %d",
        "USPTO trademark: None listed": "Marchio USPTO: nessuno registrato",
        "Sources: MyFonts, Adobe Fonts, Google Fonts, Seemann, ATF, USPTO. Double-click a row to open. Not legal clearance.":
            "Fonti: MyFonts, Adobe Fonts, Google Fonts, Seemann, ATF, USPTO. Doppio clic su una riga per aprire. Non è una verifica legale.",
        "No matching fonts found on Fontdata.": "Nessun font corrispondente trovato su Fontdata.",
        "Family name updated to '%s'. Click Apply to Font to write parameters.":
            "Nome famiglia aggiornato a «%s». Clicca Applica al font per salvare i parametri.",
    }

    def _language():
        try:
            return str(NSLocale.preferredLanguages()[0])[:2]
        except (IndexError, AttributeError, TypeError):
            return "en"

    LANG = _language()

    def tr(text):
        return IT.get(text, text) if LANG == "it" else text

    def count_text(n, one, many):
        return tr(one) if n == 1 else tr(many) % n

    FIELD_TITLES = {
        "weight": "Weight class", "width": "Width class", "family": "Windows family", "style": "Windows style",
        "sub": "Typographic style", "ps": "PostScript name", "link": "Linked style",
        "bold": "Bold flag", "italic": "Italic flag",
    }

    def show_value(value):
        if value is None or value == "":
            return "—"
        if isinstance(value, bool):
            return tr("yes") if value else tr("no")
        return str(value)

    def guarded(method):
        """A failing callback must never leave the window silent: log it and say so in the status line."""
        @functools.wraps(method)
        def wrapper(self, *args, **kwargs):
            try:
                return method(self, *args, **kwargs)
            except Exception:
                print("TypeName & Linker:\n" + traceback.format_exc())
                try:
                    self.w.status.set(tr("Something went wrong. Details are in the Macro Window."))
                    Glyphs.showMacroWindow()
                except Exception:
                    pass
        return wrapper

    DEFAULTS_PRESET = "com.unio.TypeNameAndLinker.preset"
    DEFAULTS_VIEW = "com.unio.TypeNameAndLinker.view"

    def get_default(key):
        try:
            return Glyphs.defaults[key]
        except KeyError:
            return None

    VERDICT_COLORS = {
        "ok": lambda: NSColor.systemGreenColor(),
        "warning": lambda: NSColor.systemOrangeColor(),
        "error": lambda: NSColor.systemRedColor(),
    }
    MARKS = {"error": "✕", "warning": "!", None: "✓"}

    class StyleLinkerWindow(object):

        def __init__(self, font, on_close=None):
            self.font = font
            saved = get_default(DEFAULTS_PRESET)
            self.preset = PRESET_BY_KEY.get(saved, PRESETS[0])
            self.engine = Engine(font, self.preset)
            self.undo = None
            self.selected = None
            self._rows = []
            self._check_urls = []
            self._nc_match_urls = []
            self._namecheck_cache = {}
            self._namecheck_errors = {}
            self._namecheck_inflight = set()
            self._is_closed = False
            self._busy = False
            self.on_close = on_close

            self.w = vanilla.Window((960, 680), "TypeName & Linker", minSize=(880, 520),
                                    autosaveName="com.unio.TypeNameAndLinker.window")
            w = self.w

            w.family = vanilla.TextBox((PAD, 14, -320, 26), "")
            w.family.getNSTextField().setFont_(NSFont.boldSystemFontOfSize_(18))
            w.summary = vanilla.TextBox((PAD, 42, -330, 16), "", sizeStyle="small")
            w.summary.getNSTextField().setTextColor_(NSColor.secondaryLabelColor())
            w.verdict = vanilla.TextBox((-320, 16, -PAD, 18), "", alignment="right")
            w.nc_status = vanilla.TextBox((-320, 42, -PAD, 16), "", sizeStyle="small", alignment="right")

            view = get_default(DEFAULTS_VIEW)
            view = view if view in (0, 1, 2, 3, 4) else 0
            w.mode = vanilla.SegmentedButton((PAD, 72, 460, 24),
                                             [dict(title=tr(t)) for t in ("Grid", "Table", "Changes", "Checks", "Name Check")],
                                             callback=self._mode_changed)
            w.mode.set(view)
            w.preset = vanilla.PopUpButton((-230, 72, -PAD, 24), [tr(p.title) for p in PRESETS],
                                           callback=self._preset_changed)
            w.preset.set(PRESETS.index(self.preset))

            self.grid = StyleGridView.alloc().initWithFrame_(NSMakeRect(0, 0, 900, 400))
            self.grid.on_select = self._grid_selected
            w.grid = vanilla.ScrollView((PAD, 108, -PAD, -76), self.grid, hasHorizontalScroller=False,
                                        autohidesScrollers=True)
            w.grid.getNSScrollView().setBackgroundColor_(NSColor.textBackgroundColor())

            columns = [
                dict(title=tr("Style"), key="style", width=160, editable=False),
                dict(title=tr("Role"), key="role", width=82, editable=False),
                dict(title=tr("Linked to"), key="link", width=130, editable=False),
                dict(title=tr("Windows family"), key="family", width=170, editable=True),
                dict(title=tr("Weight"), key="wc", width=56, editable=True),
                dict(title=tr("Width"), key="wd", width=52, editable=True),
                dict(title=tr("PostScript name"), key="ps", width=180, editable=False),
                dict(title=tr("Changes"), key="delta", width=62, editable=False),
                dict(title="", key="mark", width=24, editable=False),
            ]
            w.table = vanilla.List((PAD, 108, -PAD, -76), [], columnDescriptions=columns,
                                   selectionCallback=self._table_selected, editCallback=self._table_edited,
                                   drawFocusRing=False)

            change_columns = [
                dict(title=tr("Style"), key="style", width=170),
                dict(title=tr("Field"), key="field", width=140),
                dict(title=tr("Current"), key="old", width=230),
                dict(title=tr("New"), key="new"),
            ]
            w.changes = vanilla.List((PAD, 108, -PAD, -76), [], columnDescriptions=change_columns, drawFocusRing=False)

            check_columns = [
                dict(title="", key="mark", width=24),
                dict(title=tr("Check"), key="check", width=150),
                dict(title=tr("Style"), key="style", width=220),
                dict(title=tr("Detail"), key="detail"),
            ]
            w.checks = vanilla.List((PAD, 108, -PAD, -76), [], columnDescriptions=check_columns,
                                    doubleClickCallback=self._check_double_clicked, drawFocusRing=False)

            w.nc_box = vanilla.Group((PAD, 108, -PAD, -76))
            w.nc_box.input = vanilla.EditText((0, 0, -390, 24), text=self.engine.family,
                                              placeholder=tr("Font family name…"), callback=self._nc_input_changed)
            w.nc_box.check = vanilla.Button((-380, 0, 110, 24), tr("Check"), callback=self._nc_check_clicked)
            w.nc_box.open_web = vanilla.Button((-260, 0, 130, 24), tr("Open Fontdata"), callback=self._nc_open_clicked)
            w.nc_box.use_name = vanilla.Button((-120, 0, 120, 24), tr("Set Family"), callback=self._nc_use_clicked)

            w.nc_box.banner = vanilla.Box((0, 34, 0, 56))
            w.nc_box.banner.headline = vanilla.TextBox((14, 10, -290, 18), "")
            w.nc_box.banner.headline.getNSTextField().setFont_(NSFont.boldSystemFontOfSize_(13))
            w.nc_box.banner.subline = vanilla.TextBox((14, 30, -290, 16), "", sizeStyle="small")
            w.nc_box.banner.subline.getNSTextField().setTextColor_(NSColor.secondaryLabelColor())
            w.nc_box.banner.counts = vanilla.TextBox((-280, 18, -14, 18), "", sizeStyle="small", alignment="right")
            w.nc_box.banner.counts.getNSTextField().setTextColor_(NSColor.secondaryLabelColor())

            nc_columns = [
                dict(title=tr("Match"), key="kind", width=86),
                dict(title=tr("Font Name"), key="name", width=210),
                dict(title=tr("Source"), key="source", width=190),
                dict(title=tr("Designer / Foundry"), key="detail"),
            ]
            w.nc_box.matches = vanilla.List((0, 98, 0, -24), [], columnDescriptions=nc_columns,
                                            doubleClickCallback=self._nc_match_double_clicked, drawFocusRing=False)
            w.nc_box.note = vanilla.TextBox(
                (0, -18, 0, 16),
                tr("Sources: MyFonts, Adobe Fonts, Google Fonts, Seemann, ATF, USPTO. Double-click a row to open. Not legal clearance."),
                sizeStyle="mini",
            )
            w.nc_box.note.getNSTextField().setTextColor_(NSColor.tertiaryLabelColor())

            w.rule = vanilla.HorizontalLine((PAD, -66, -PAD, 1))
            w.sel_label = vanilla.TextBox((PAD, -52, 210, 18), "", sizeStyle="small")
            w.sel_label.getNSTextField().setTextColor_(NSColor.secondaryLabelColor())
            w.role = vanilla.SegmentedButton((240, -56, 280, 24),
                                             [dict(title=tr(ROLE_TITLES[r])) for r in ROLES],
                                             callback=self._role_changed, sizeStyle="small")
            w.redetect = vanilla.Button((-350, -56, 100, 24), tr("Re-detect"), callback=self._redetect)
            w.revert = vanilla.Button((-240, -56, 90, 24), tr("Revert"), callback=self._revert)
            w.apply = vanilla.Button((-140, -56, 120, 24), tr("Apply to Font"), callback=self._apply)
            w.setDefaultButton(w.apply)
            w.status = vanilla.TextBox((PAD, -26, -PAD, 16), "", sizeStyle="mini")
            w.status.getNSTextField().setTextColor_(NSColor.secondaryLabelColor())

            w.bind("close", self._closed)
            self._show_view(view)
            self.refresh()
            w.status.set(tr(self.preset.note))
            w.open()
            self.grid.setFrameSize_((self.grid._clip_width(), self.grid.frame().size.height))
            self.grid.setNeedsDisplay_(True)
            if view == 4:
                self._maybe_autocheck_name()

        # --- state -----------------------------------------------------------

        def refresh(self):
            self._busy = True
            try:
                e = self.engine
                issues = e.audit()
                severity = Engine.severity_by_style(issues)
                changed = [s for s in e.all if s.changes()]

                self.w.family.set(e.family)
                parts = [tr("%d static") % len(e.styles)]
                if e.variable:
                    parts.append(tr("%d variable") % len(e.variable))
                if e.skipped:
                    parts.append(tr("%d inactive skipped") % e.skipped)
                parts.append(tr("%d will change") % len(changed) if changed else tr("Nothing to change"))
                self.w.summary.set(" · ".join(parts))

                errors = sum(1 for i in issues if i.severity == "error")
                warnings = len(issues) - errors
                if errors:
                    text, kind = count_text(errors, "1 error", "%d errors"), "error"
                    if warnings:
                        text += " · " + count_text(warnings, "1 warning", "%d warnings")
                elif warnings:
                    text, kind = count_text(warnings, "1 warning", "%d warnings"), "warning"
                else:
                    text, kind = tr("No issues"), "ok"
                self.w.verdict.set(text)
                self.w.verdict.getNSTextField().setTextColor_(VERDICT_COLORS[kind]())

                if self.selected is not None and self.selected not in e.all:
                    self.selected = next((s for s in e.all if s.name == self.selected.name), None)

                self.grid.set_data(e.matrix(), self.selected, severity)

                self._rows = list(e.all)
                self.w.table.set([dict(
                    style=s.name, role=tr(s.role_title), link=s.link or "—", family=s.win_family,
                    wc=str(s.weight_class), wd=str(s.width_class), ps=s.ps_name,
                    delta=str(len(s.changes())) if s.changes() else "", mark=MARKS[severity.get(s)])
                    for s in self._rows])

                self.w.changes.set([dict(style=s.name, field=tr(FIELD_TITLES[f]), old=show_value(old), new=show_value(new))
                                    for s in changed for f, old, new in s.changes()])

                if issues:
                    items = [dict(mark=MARKS[i.severity], check=tr(i.check),
                                  style=", ".join(s.name for s in i.styles[:3]) + (" …" if len(i.styles) > 3 else ""),
                                  detail=i.message) for i in issues]
                    self._check_urls = [None] * len(items)
                else:
                    items = [dict(mark=MARKS[None], check=tr("All checks"), style="", detail=tr("Nothing to fix."))]
                    self._check_urls = [None]

                fam_key = e.family.lower()
                nc = self._namecheck_cache.get(fam_key)
                if nc:
                    has_hits = bool(nc["exact"] or nc["similar"] or nc.get("partial") or nc["trademark"])
                    items.append(dict(
                        mark=MARKS["warning" if has_hits else None],
                        check=tr("Name availability"),
                        style=nc["query"],
                        detail=self._format_namecheck_detail(nc),
                    ))
                    self._check_urls.append(nc["url"])

                self.w.checks.set(items)

                self.w.revert.enable(self.undo is not None)
                self._sync_namecheck_ui()
                self._update_selection_ui()
            finally:
                self._busy = False

        def _update_selection_ui(self):
            s = self.selected
            if s is None:
                self.w.sel_label.set(tr("No style selected"))
                self.w.role.enable(False)
                return
            self.w.sel_label.set(s.name)
            self.w.role.enable(not s.is_variable)
            self.w.role.set(ROLES.index(s.role))
            if s in self._rows:
                self.w.table.setSelection([self._rows.index(s)])

        def _select(self, style):
            self.selected = style
            self.grid.selected = style
            self.grid.setNeedsDisplay_(True)
            self._busy = True
            try:
                self._update_selection_ui()
            finally:
                self._busy = False

        def _show_view(self, index):
            self.w.grid.show(index == 0)
            self.w.table.show(index == 1)
            self.w.changes.show(index == 2)
            self.w.checks.show(index == 3)
            self.w.nc_box.show(index == 4)

        def _rebuild(self, trust_existing=True):
            self.engine = Engine(self.font, self.preset, trust_existing=trust_existing)
            self.refresh()

        # --- callbacks -------------------------------------------------------

        @guarded
        def _mode_changed(self, sender):
            index = sender.get()
            self._show_view(index)
            Glyphs.defaults[DEFAULTS_VIEW] = index
            if index == 4:
                self._maybe_autocheck_name()

        @guarded
        def _preset_changed(self, sender):
            self.preset = PRESETS[sender.get()]
            Glyphs.defaults[DEFAULTS_PRESET] = self.preset.key
            self._rebuild()
            self.w.status.set(tr(self.preset.note))

        @guarded
        def _grid_selected(self, style):
            self._select(style)

        @guarded
        def _table_selected(self, sender):
            if self._busy:
                return
            sel = sender.getSelection()
            self._select(self._rows[sel[0]] if sel else None)

        @guarded
        def _table_edited(self, sender):
            if self._busy:
                return
            for s, row in zip(self._rows, sender.get()):
                if s.is_variable:
                    continue
                wc, wd = _as_int(row["wc"]), _as_int(row["wd"])
                if wc and 1 <= wc <= 1000:
                    s.weight_class = wc
                if wd and 1 <= wd <= 9:
                    s.width_class = wd
                family = str(row["family"]).strip()
                if family:
                    s.win_family = family
            self.refresh()

        @guarded
        def _role_changed(self, sender):
            if self.selected is None:
                return
            self.engine.set_role(self.selected, ROLES[sender.get()])
            self.refresh()
            self.w.status.set(tr("%s is now %s.") % (self.selected.name, tr(ROLE_TITLES[self.selected.role])))

        @guarded
        def _redetect(self, sender):
            self._rebuild(trust_existing=False)
            self.w.status.set(tr("Recomputed from the instance names."))

        @staticmethod
        def _format_namecheck_detail(nc):
            if not nc["exact"] and not nc["similar"] and not nc.get("partial") and not nc["trademark"]:
                return tr("No matches on Fontdata (not legal clearance). Double-click to open.")
            parts = [tr("%d exact, %d similar, %d partial") % (nc["exact"], nc["similar"], nc.get("partial", 0))]
            if nc["trademark"]:
                parts.append(tr("USPTO trademark: %s") % nc["trademark"])
            parts.append(tr("Double-click to open."))
            return " · ".join(parts)

        @staticmethod
        def _dispatch_main(fn):
            if AppHelper is not None:
                AppHelper.callAfter(fn)
            else:
                NSOperationQueue.mainQueue().addOperationWithBlock_(fn)

        def _sync_namecheck_ui(self):
            fam = self.engine.family
            fam_key = fam.lower()
            if fam_key in self._namecheck_inflight:
                nc_text, nc_color = tr("Fontdata: checking…"), NSColor.secondaryLabelColor()
            elif fam_key in self._namecheck_cache:
                nc = self._namecheck_cache[fam_key]
                if nc["exact"] > 0:
                    nc_text = tr("Fontdata: %d exact") % nc["exact"]
                    if nc["trademark"]:
                        nc_text += " · " + tr("Trademark")
                    nc_color = NSColor.systemRedColor()
                elif nc["trademark"]:
                    nc_text, nc_color = tr("Fontdata: USPTO trademark"), NSColor.systemRedColor()
                elif nc["similar"] > 0:
                    nc_text, nc_color = tr("Fontdata: %d similar") % nc["similar"], NSColor.systemOrangeColor()
                elif nc.get("partial", 0) > 0:
                    nc_text, nc_color = tr("Fontdata: %d partial") % nc["partial"], NSColor.systemOrangeColor()
                else:
                    nc_text, nc_color = tr("Fontdata: no matches"), NSColor.systemGreenColor()
            elif fam_key in self._namecheck_errors:
                nc_text, nc_color = tr("Fontdata: check failed"), NSColor.systemRedColor()
            else:
                nc_text, nc_color = tr("Fontdata: not checked"), NSColor.tertiaryLabelColor()
            self.w.nc_status.set(nc_text)
            self.w.nc_status.getNSTextField().setTextColor_(nc_color)

            query = (self.w.nc_box.input.get() or "").strip()
            q_key = query.lower()
            checking = q_key in self._namecheck_inflight
            self.w.nc_box.check.enable(bool(query) and not checking)
            self.w.nc_box.open_web.enable(bool(query))
            self.w.nc_box.use_name.enable(bool(query) and query != fam)

            banner = self.w.nc_box.banner
            cached = self._namecheck_cache.get(q_key)
            err = self._namecheck_errors.get(q_key)
            rows = []
            urls = []

            if checking:
                banner.headline.set(tr("Checking '%s' on Fontdata…") % query)
                banner.headline.getNSTextField().setTextColor_(NSColor.labelColor())
                banner.subline.set(tr("Querying MyFonts, Adobe Fonts, Google Fonts, historical catalogs, and USPTO trademarks."))
                banner.counts.set("")
            elif err:
                banner.headline.set(tr("Could not reach namecheck.fontdata.com"))
                banner.headline.getNSTextField().setTextColor_(NSColor.systemRedColor())
                banner.subline.set(err)
                banner.counts.set("")
            elif cached:
                exact, similar, partial, tm = cached["exact"], cached["similar"], cached.get("partial", 0), cached["trademark"]
                if exact > 0 or tm:
                    tone, headline = NSColor.systemRedColor(), tr("Potential name conflict for '%s'") % cached["query"]
                elif similar > 0 or partial > 0:
                    tone, headline = NSColor.systemOrangeColor(), tr("Similar typeface names found for '%s'") % cached["query"]
                else:
                    tone, headline = NSColor.systemGreenColor(), tr("No matches found for '%s'") % cached["query"]
                banner.headline.set(headline)
                banner.headline.getNSTextField().setTextColor_(tone)
                if tm:
                    banner.subline.set(cached.get("trademark_detail") or (tr("USPTO trademark: %s") % tm))
                else:
                    banner.subline.set(tr("USPTO trademark: None listed"))
                banner.counts.set(tr("Exact: %d · Similar: %d · Partial: %d") % (exact, similar, partial))
                matches = cached.get("matches") or []
                if matches:
                    for m in matches:
                        rows.append(dict(
                            kind=tr(m["kind"]),
                            name=m["name"],
                            source=m["source"],
                            detail=tr(m["detail"]) if m["detail"] == "Similar typeface name" else m["detail"],
                        ))
                        urls.append(m.get("url"))
                else:
                    rows.append(dict(kind="—", name=cached["query"], source="Fontdata",
                                     detail=tr("No matching fonts found on Fontdata.")))
                    urls.append(cached.get("url"))
            else:
                banner.headline.set(tr("Fontdata Name & Trademark Check"))
                banner.headline.getNSTextField().setTextColor_(NSColor.labelColor())
                banner.subline.set(tr("Click Check to query '%s' on namecheck.fontdata.com.") % query)
                banner.counts.set("")

            self._nc_match_urls = urls
            self.w.nc_box.matches.set(rows)

        @guarded
        def _nc_match_double_clicked(self, sender):
            sel = sender.getSelection()
            if not sel:
                return
            idx = sel[0]
            if 0 <= idx < len(self._nc_match_urls) and self._nc_match_urls[idx]:
                NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(self._nc_match_urls[idx]))

        def _maybe_autocheck_name(self):
            query = (self.w.nc_box.input.get() or "").strip() or self.engine.family
            q_key = query.lower()
            if q_key and q_key not in self._namecheck_cache and q_key not in self._namecheck_inflight:
                self._start_namecheck(query)

        def _start_namecheck(self, query):
            q_key = query.lower()
            if q_key in self._namecheck_inflight:
                return
            self._namecheck_inflight.add(q_key)
            self._namecheck_errors.pop(q_key, None)
            self._sync_namecheck_ui()
            self.w.status.set(tr("Checking '%s' on Fontdata…") % query)

            def worker():
                result, error = None, None
                try:
                    result = check_fontdata_name(query)
                except Exception as exc:
                    error = str(exc)
                self._dispatch_main(lambda: self._namecheck_finished(query, result, error))

            threading.Thread(target=worker, daemon=True).start()

        @guarded
        def _nc_input_changed(self, sender):
            self._sync_namecheck_ui()

        @guarded
        def _nc_check_clicked(self, sender):
            query = (self.w.nc_box.input.get() or "").strip()
            if query:
                self._namecheck_cache.pop(query.lower(), None)
                self._start_namecheck(query)

        @guarded
        def _nc_open_clicked(self, sender):
            query = (self.w.nc_box.input.get() or "").strip()
            if not query:
                return
            url = FONTDATA_WEB_URL + "?" + urllib.parse.urlencode({"q": query})
            NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))

        @guarded
        def _nc_use_clicked(self, sender):
            query = (self.w.nc_box.input.get() or "").strip()
            if not query or query == self.engine.family:
                return
            self.font.familyName = query
            self._rebuild(trust_existing=False)
            self.w.status.set(tr("Family name updated to '%s'. Click Apply to Font to write parameters.") % query)

        @guarded
        def _namecheck_finished(self, query, result, error):
            if self._is_closed:
                return
            q_key = query.lower()
            self._namecheck_inflight.discard(q_key)
            if error is not None:
                self._namecheck_errors[q_key] = error
                self._sync_namecheck_ui()
                self.w.status.set(tr("Fontdata check failed: %s") % error)
                return
            self._namecheck_cache[q_key] = result
            self.refresh()
            self.w.status.set(tr("Fontdata (%s): %s") % (result["query"], self._format_namecheck_detail(result)))

        @guarded
        def _check_double_clicked(self, sender):
            sel = sender.getSelection()
            if not sel:
                return
            idx = sel[0]
            if 0 <= idx < len(self._check_urls) and self._check_urls[idx]:
                NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(self._check_urls[idx]))

        @guarded
        def _apply(self, sender):
            if self.font not in Glyphs.fonts:
                self.w.status.set(tr("This font is no longer open."))
                return
            engine = self.engine
            problems = engine.apply()
            self.undo = engine.undo
            mismatches = engine.verify()
            for line in problems:
                print("TypeName & Linker: " + line)
            for name, field, expected, stored in mismatches:
                print("TypeName & Linker: %s / %s: expected %r, font has %r" % (name, field, expected, stored))
            count = len(engine.all)
            message = tr("Wrote 1 instance.") if count == 1 else tr("Wrote %d instances.") % count
            if mismatches:
                message += " " + tr("Verification found %d differences (see Macro Window).") % len(mismatches)
            elif problems:
                message += " " + tr("%d properties not supported by this Glyphs version (see Macro Window).") % len(problems)
            else:
                message += " " + tr("Verified against the font.")
            self._rebuild()
            self.w.status.set(message)

        @guarded
        def _revert(self, sender):
            if self.undo is None:
                return
            problems = self.engine.restore(self.undo)
            for line in problems:
                print("TypeName & Linker: " + line)
            self.undo = None
            self._rebuild()
            self.w.status.set(tr("Reverted to the state before the last Apply."))

        def _closed(self, sender):
            self._is_closed = True
            if self.on_close:
                self.on_close(self)


# ==============================================================================
# 5. PLUGIN
# ==============================================================================

class TypeNameAndLinkerPlugin(GeneralPlugin):

    @objc.python_method
    def settings(self):
        self.name = Glyphs.localize({"en": "TypeName & Linker", "it": "TypeName & Linker"})
        self._window = None

    @objc.python_method
    def start(self):
        newMenuItem = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(self.name, "showWindow:", "")
        newMenuItem.setTarget_(self)
        Glyphs.menu[WINDOW_MENU].append(newMenuItem)

    def showWindow_(self, sender):
        font = Glyphs.font
        if font is None:
            Glyphs.showNotification(self.name, "Open a font first.")
            return
        current = self._window
        if current is not None and current.font is font:
            current.w.getNSWindow().makeKeyAndOrderFront_(None)
            return
        self._window = StyleLinkerWindow(font, on_close=self._window_closed)

    @objc.python_method
    def _window_closed(self, window):
        if self._window is window:
            self._window = None

    @objc.python_method
    def __file__(self):
        return __file__


if __name__ == "__main__" and HAVE_GLYPHS:
    if Glyphs.font:
        StyleLinkerWindow(Glyphs.font)
    else:
        Glyphs.showNotification("TypeName & Linker", "Open a font first.")
