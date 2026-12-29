"""Map MFA word spans back to the unchanged adopted text.

Also provides reversible English spoken-form expansion (numbers, years,
currency, percentages, ordinals, dotted initials, alphanumeric tokens, and
compounds) so MFA aligns spoken pronunciation without altering display text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
)
_TENS = (
    "", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
)
_ORDINAL_ONES = {
    1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth",
    6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth",
    11: "eleventh", 12: "twelfth", 13: "thirteenth", 14: "fourteenth",
    15: "fifteenth", 16: "sixteenth", 17: "seventeenth", 18: "eighteenth",
    19: "nineteenth",
}
_ORDINAL_TENS = {
    20: "twentieth", 30: "thirtieth", 40: "fortieth", 50: "fiftieth",
    60: "sixtieth", 70: "seventieth", 80: "eightieth", 90: "ninetieth",
}
_DECADE_PLURALS = {
    20: "twenties", 30: "thirties", 40: "forties", 50: "fifties",
    60: "sixties", 70: "seventies", 80: "eighties", 90: "nineties",
}
_CURRENCY_UNITS = {
    "$": ("dollar", "dollars"),
    "£": ("pound", "pounds"),
    "€": ("euro", "euros"),
}
_SCALES = (
    (1_000_000_000, "billion"),
    (1_000_000, "million"),
    (1_000, "thousand"),
)


def _int_to_words(number: int) -> list[str]:
    if number < 0:
        return ["minus", *_int_to_words(-number)]
    if number < 20:
        return [_ONES[number]]
    if number < 100:
        tens, rem = divmod(number, 10)
        return [_TENS[tens]] if rem == 0 else [_TENS[tens], _ONES[rem]]
    if number < 1000:
        hundreds, rem = divmod(number, 100)
        out = [_ONES[hundreds], "hundred"]
        if rem:
            out.extend(_int_to_words(rem))
        return out
    for divisor, label in _SCALES:
        if number >= divisor:
            major, rem = divmod(number, divisor)
            out = [*_int_to_words(major), label]
            if rem:
                out.extend(_int_to_words(rem))
            return out
    return [_ONES[int(ch)] for ch in str(number)]


def _ordinal_to_words(number: int) -> list[str]:
    if number in _ORDINAL_ONES:
        return [_ORDINAL_ONES[number]]
    if number in _ORDINAL_TENS:
        return [_ORDINAL_TENS[number]]
    if number < 100:
        tens = (number // 10) * 10
        rem = number % 10
        return [_TENS[tens // 10], _ORDINAL_ONES[rem]]
    words = _int_to_words(number)
    last = words[-1]
    if last == "hundred":
        words[-1] = "hundredth"
    elif last == "thousand":
        words[-1] = "thousandth"
    elif last == "million":
        words[-1] = "millionth"
    elif last == "billion":
        words[-1] = "billionth"
    elif last in _ONES:
        idx = _ONES.index(last)
        if idx in _ORDINAL_ONES:
            words[-1] = _ORDINAL_ONES[idx]
    elif last in _TENS:
        idx = _TENS.index(last) * 10
        if idx in _ORDINAL_TENS:
            words[-1] = _ORDINAL_TENS[idx]
    return words


def _year_to_words(year: int) -> list[str]:
    if 2000 <= year <= 2009:
        rem = year - 2000
        return ["two", "thousand"] if rem == 0 else ["two", "thousand", _ONES[rem]]
    if year % 100 == 0 and 1100 <= year <= 1900:
        return [*_int_to_words(year // 100), "hundred"]
    century, rem = divmod(year, 100)
    if rem == 0:
        return [*_int_to_words(century), "hundred"]
    if rem < 10:
        return [*_int_to_words(century), "oh", _ONES[rem]]
    return [*_int_to_words(century), *_int_to_words(rem)]


def _decimal_to_words(raw: str) -> list[str]:
    whole_str, frac_str = raw.split(".", 1)
    whole_val = int(whole_str.replace(",", "")) if whole_str else 0
    out = _int_to_words(whole_val)
    out.append("point")
    out.extend(_ONES[int(ch)] for ch in frac_str if ch.isdigit())
    return out


def _number_token_to_words(raw: str, *, allow_year: bool = True) -> list[str]:
    clean = raw.replace(",", "")
    if "." in clean:
        return _decimal_to_words(clean)
    if not clean.isdigit():
        return []
    val = int(clean)
    if len(clean) == 4 and "," not in raw and allow_year and 1100 <= val <= 2099:
        return _year_to_words(val)
    if len(clean) > 1 and clean.startswith("0"):
        return [_ONES[int(ch)] for ch in clean]
    if val <= 999_999_999_999:
        return _int_to_words(val)
    return [_ONES[int(ch)] for ch in clean]


_EDGE_PUNCT_RE = re.compile(r"^[\"'(\[{\u2018\u2019\u201c\u201d\u2014\u2013\-,.!?;:…]+|[\"'(\[{\u2018\u2019\u201c\u201d\u2014\u2013\-,.!?;:…)\]}]+$")
_DOTTED_INITIALS_RE = re.compile(r"^(?:[A-Za-z]\.){2,}[A-Za-z]?\.?$")
_CURRENCY_RE = re.compile(r"^([$£€])(\d{1,3}(?:,\d{3})*|\d+)(?:\.(\d+))?([kKmMbB])?$")
_PERCENT_RE = re.compile(r"^(\d{1,3}(?:,\d{3})*|\d+(?:\.\d+)?)%$")
_ORDINAL_RE = re.compile(r"^(\d+)(st|nd|rd|th)$", re.IGNORECASE)
_DECADE_RE = re.compile(r"^(\d{2,4})'?s$", re.IGNORECASE)
_NUMBER_RE = re.compile(r"^(\d{1,3}(?:,\d{3})*|\d+(?:\.\d+)?)$")
_ALNUM_SPLIT_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?|\d+(?:\.\d+)?")
_PURE_WORD_RE = re.compile(r"^[a-z]+(?:'[a-z]+)?$")
_SPOKEN_ABBREVS: dict[str, list[str]] = {
    "mr.": ["mister"],
    "mrs.": ["missus"],
    "ms.": ["miz"],
    "dr.": ["doctor"],
    "jr.": ["junior"],
    "sr.": ["senior"],
    "vs.": ["versus"],
    "vs": ["versus"],
    "etc.": ["et", "cetera"],
    "e.g.": ["e", "g"],
    "i.e.": ["i", "e"],
}
_SPELLED_INITIALISMS = frozenset({
    "AI", "AM", "AMD", "API", "AR", "ASR", "BGM", "CD", "CEO", "CFO", "CI", "CIA",
    "CLI", "COO", "CPL", "CPS", "CPU", "CSS", "CSV", "CTO", "DIY", "DLC", "DM",
    "DNS", "DP", "DPI", "DPS", "DVD", "ETA", "EU", "FAQ", "FBI", "FOV", "FPS",
    "FSR", "FYI", "GG", "GPU", "GTX", "HD", "HDD", "HDMI", "HDR", "HLG", "HP",
    "HR", "HTML", "HTTP", "HTTPS", "HUD", "IBM", "IDE", "IMO", "IO", "IP", "JSON",
    "KD", "KDA", "LLM", "MFA", "MIT", "MKV", "MMO", "MP", "MP3", "MP4", "NPC",
    "OCR", "OS", "OST", "PC", "PDF", "PM", "POV", "PR", "PQ", "PVE", "PVP", "QA",
    "RGB", "RNG", "RPG", "RTS", "RTX", "SDK", "SDR", "SFX", "SQL", "SRT", "SSD",
    "SSH", "SSL", "TBA", "TBD", "TCP", "TLS", "TSV", "TTS", "TV", "UDP", "UHD",
    "UI", "UK", "UN", "URI", "URL", "US", "USA", "USB", "UX", "VAD", "VFX", "VIP",
    "VPN", "VR", "VTT", "WAV", "XML", "XP", "YAML", "YUV",
})
_SPECIAL_TECH_TOKENS: dict[str, list[str]] = {
    "c++": ["c", "plus", "plus"],
    "c#": ["c", "sharp"],
    "f#": ["f", "sharp"],
    "a/b": ["a", "b"],
}
_HASH_NUM_RE = re.compile(r"^#(\d+)$")


def expand_atom_to_lab_tokens(raw_atom: str) -> list[str]:
    """Expand a single whitespace-delimited English display token into MFA lab words."""
    normalized = (
        raw_atom.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201b", "'")
        .replace("\u02bc", "'")
    )
    if normalized == "&":
        return ["and"]

    # Keep leading currency symbols and trailing % before stripping surrounding punctuation.
    core = normalized.strip(" \t\r\n\"'()[]{}\u201c\u201d\u2014\u2013,.!?;:…")
    if not core:
        return []

    if core == "&":
        return ["and"]

    stripped_outer = normalized.strip(" \"'()[]{}\u201c\u201d,;!?:")
    if stripped_outer.lower() in _SPOKEN_ABBREVS:
        return list(_SPOKEN_ABBREVS[stripped_outer.lower()])
    if core.lower() in _SPECIAL_TECH_TOKENS:
        return list(_SPECIAL_TECH_TOKENS[core.lower()])
    m_hash = _HASH_NUM_RE.match(core)
    if m_hash:
        return ["number", *_number_token_to_words(m_hash.group(1), allow_year=False)]

    # Dotted initials: U.S., U.S.A., Ph.D -> individual letters
    if _DOTTED_INITIALS_RE.match(stripped_outer):
        letters = [ch.lower() for ch in normalized if ch.isalpha()]
        if letters:
            return letters

    # Currency: $50, $1,999, $1.50, $2M
    m_cur = _CURRENCY_RE.match(core)
    if m_cur:
        symbol, whole_str, frac_str, mag = m_cur.groups()
        singular, plural = _CURRENCY_UNITS[symbol]
        whole_val = int(whole_str.replace(",", ""))
        if mag:
            mag_word = {"k": "thousand", "m": "million", "b": "billion"}[mag.lower()]
            num_words = _decimal_to_words(f"{whole_str}.{frac_str}") if frac_str else _int_to_words(whole_val)
            return [*num_words, mag_word, plural]
        if frac_str:
            if len(frac_str) == 2:
                cents = int(frac_str)
                unit = singular if whole_val == 1 else plural
                return [*_int_to_words(whole_val), unit, *_int_to_words(cents)] if cents else [*_int_to_words(whole_val), unit]
            return [*_decimal_to_words(f"{whole_str}.{frac_str}"), plural]
        unit = singular if whole_val == 1 else plural
        return [*_int_to_words(whole_val), unit]

    # Percentage: 50%, 3.5%
    m_pct = _PERCENT_RE.match(core)
    if m_pct:
        return [*_number_token_to_words(m_pct.group(1), allow_year=False), "percent"]

    # Ordinals: 1st, 2nd, 21st
    m_ord = _ORDINAL_RE.match(core)
    if m_ord:
        num = int(m_ord.group(1))
        if num >= 1:
            return _ordinal_to_words(num)

    # Decades: 1990s, 2000s, 80s
    m_dec = _DECADE_RE.match(core)
    if m_dec:
        digits = m_dec.group(1)
        val = int(digits)
        if len(digits) == 2 and val in _DECADE_PLURALS:
            return [_DECADE_PLURALS[val]]
        if len(digits) == 4 and 1100 <= val <= 2090 and val % 10 == 0:
            if val == 2000:
                return ["two", "thousands"]
            century, rem = divmod(val, 100)
            if rem == 0:
                return [*_int_to_words(century), "hundreds"]
            if rem in _DECADE_PLURALS:
                return [*_int_to_words(century), _DECADE_PLURALS[rem]]

    # Pure numbers & years
    m_num = _NUMBER_RE.match(core)
    if m_num:
        return _number_token_to_words(m_num.group(1), allow_year=True)

    # Split hyphenated/slashed/em-dash compounds cleanly while handling embedded digits
    subparts = [part for part in re.split(r"[\-/\u2013\u2014]+", core) if part]
    if len(subparts) > 1:
        tokens: list[str] = []
        for part in subparts:
            tokens.extend(expand_atom_to_lab_tokens(part))
        return tokens

    # Simple alphabetic word (with optional apostrophe)
    lowered = core.lower()
    if _PURE_WORD_RE.match(lowered):
        # Expand known initialisms (API, GPU, LLM...) & short consonant-only all-caps acronyms (e.g. "BGP")
        base_alpha = core.rstrip("'s") if core.endswith("'s") else core
        if base_alpha.isupper() and (
            base_alpha in _SPELLED_INITIALISMS
            or (2 <= len(base_alpha) <= 4 and not any(ch in "AEIOUY" for ch in base_alpha))
        ):
            letters = list(base_alpha.lower())
            if core.endswith("'s"):
                letters[-1] = letters[-1] + "'s"
            return letters
        return [lowered]

    # Mixed alphanumeric (e.g., 3D, 4K, PS2, v2, H2O, RTX5090)
    pieces = _ALNUM_SPLIT_RE.findall(core)
    if pieces:
        tokens = []
        for piece in pieces:
            if piece[0].isdigit():
                tokens.extend(_number_token_to_words(piece, allow_year=False))
            else:
                low_piece = piece.lower()
                # Short all-caps consonant acronyms adjacent to digits (PS2 -> p s two, 3D -> three d)
                if piece.isupper() and len(piece) <= 3 and not any(ch in "AEIOU" for ch in piece):
                    tokens.extend(list(low_piece))
                else:
                    tokens.append(low_piece)
        return tokens

    fallback = re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", lowered)
    return fallback


def prepare_mfa_lab(text: str, tokenize: Callable[[str], list[str]] | None = None) -> tuple[str, list[dict[str, Any]]]:
    """Build a normalized MFA ``.lab`` string plus a reversible atom plan.

    Every entry in ``atom_plan`` preserves the exact ``[start, end]`` slice in
    the unchanged display ``text`` alongside the ``lab_tokens`` submitted to MFA.
    """
    atoms: list[dict[str, Any]] = []
    leading = 0
    for match in re.finditer(r"\S+", text):
        raw = match.group()
        lab_tokens = expand_atom_to_lab_tokens(raw)
        has_display_key = bool(_key(raw, tokenize)) if tokenize is not None else bool(lab_tokens)
        if not lab_tokens and not has_display_key:
            if atoms:
                atoms[-1]["end"] = match.end()
            continue
        if not lab_tokens:
            # Keep fallback token if display tokenizer recognizes characters (e.g. non-ASCII letters)
            lab_tokens = [tok.replace("'", "") for tok in (tokenize(raw) if tokenize else []) if tok]
        if not lab_tokens:
            if atoms:
                atoms[-1]["end"] = match.end()
            continue
        atoms.append(
            {
                "start": leading if not atoms else match.start(),
                "end": match.end(),
                "text": raw,
                "lab_tokens": lab_tokens,
            }
        )
    lab_text = " ".join(tok for atom in atoms for tok in atom["lab_tokens"])
    return lab_text, atoms


def _key(text: str, tokenize) -> str:
    return "".join(tokenize(text)).replace("'", "")


def map_display_words(text: str, words: list[dict], tokenize) -> list[dict]:
    atoms = []
    leading = 0
    for match in re.finditer(r"\S+", text):
        key = _key(match.group(), tokenize)
        if not key:
            if atoms:
                atoms[-1]["end"] = match.end()
            continue
        atoms.append({"start": leading if not atoms else match.start(), "end": match.end(), "key": key})
    mapped = []
    left = right = 0
    while left < len(atoms) and right < len(words):
        atom_start, word_start = left, right
        source_key = atoms[left]["key"]
        aligned_key = _key(words[right]["word"], tokenize)
        if not aligned_key:
            raise ValueError("MFA word has no source mapping")
        while source_key != aligned_key:
            if source_key.startswith(aligned_key) and right + 1 < len(words):
                right += 1
                aligned_key += _key(words[right]["word"], tokenize)
            elif aligned_key.startswith(source_key) and left + 1 < len(atoms):
                left += 1
                source_key += atoms[left]["key"]
            else:
                raise ValueError("MFA words do not map to the adopted draft")
        start, end = atoms[atom_start]["start"], atoms[left]["end"]
        mapped.append({"word": text[start:end].strip(), "start": words[word_start]["start"],
                       "end": words[right]["end"], "source_range": [start, end]})
        left += 1
        right += 1
    if left != len(atoms) or right != len(words) or not mapped:
        raise ValueError("incomplete MFA source mapping")
    return mapped


def map_expanded_mfa_words(
    text: str,
    words: list[dict[str, Any]],
    atom_plan: list[dict[str, Any]],
    tokenize: Callable[[str], list[str]],
) -> list[dict[str, Any]]:
    """Aggregate MFA words produced from ``prepare_mfa_lab`` back to display words.

    Each display atom (e.g., ``$1,999`` or ``2024``) spans from the start of
    its first expanded MFA word to the end of its last expanded MFA word,
    leaving display text and ``source_range`` completely untouched.
    """
    if not atom_plan or not words:
        raise ValueError("incomplete MFA source mapping")

    mapped: list[dict[str, Any]] = []
    left = right = 0
    while left < len(atom_plan) and right < len(words):
        atom_start, word_start = left, right
        expected_key = "".join(_key(tok, tokenize) for tok in atom_plan[left]["lab_tokens"])
        aligned_key = _key(words[right]["word"], tokenize)
        if not expected_key or not aligned_key:
            raise ValueError("MFA word has no source mapping")
        while expected_key != aligned_key:
            if expected_key.startswith(aligned_key) and right + 1 < len(words):
                right += 1
                aligned_key += _key(words[right]["word"], tokenize)
            elif aligned_key.startswith(expected_key) and left + 1 < len(atom_plan):
                left += 1
                expected_key += "".join(_key(tok, tokenize) for tok in atom_plan[left]["lab_tokens"])
            else:
                raise ValueError("MFA words do not map to the adopted draft")
        start, end = int(atom_plan[atom_start]["start"]), int(atom_plan[left]["end"])
        mapped.append(
            {
                "word": text[start:end].strip(),
                "start": float(words[word_start]["start"]),
                "end": float(words[right]["end"]),
                "source_range": [start, end],
            }
        )
        left += 1
        right += 1
    if left != len(atom_plan) or right != len(words) or not mapped:
        raise ValueError("incomplete MFA source mapping")
    return mapped
