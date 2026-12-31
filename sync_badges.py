#!/usr/bin/env python3
"""Convert Prokyro's AIOStreams Cinema Badges into Strand's filter/group format."""
import argparse
import datetime
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

SOURCE = "https://community.aiostreams.org/s/byefpf2tvs"
CLEAR = "#00000000"
GROUPS = {
    "resolution": "Resolution", "source": "Release Source",
    "dynamic-range": "Dynamic Range & Color", "processing": "Video Processing",
    "editions": "Editions & Cuts", "release": "Release & Pack",
    "audio-codec": "Audio Codecs", "audio-channels": "Audio Channels",
    "video-codec": "Video Codecs", "addons": "Add-ons & Indexers",
    "services": "Playback Services", "languages": "Audio Languages", "subtitles": "Subtitle Languages",
}
# Custom rules for translating metadata-specific tokens into text patterns.
SOURCE_PATTERNS = {
    "REMUX": r"(?<![a-z0-9])(?:remux|bdremux)(?![a-z0-9])",
    "Blu-ray Disc": r"(?<![a-z0-9])(?:blu[ ._-]?ray|b[dr][ ._-]?rip)(?![a-z0-9])",
    "WEB-DL": r"(?<![a-z0-9])web[ ._-]?dl(?![a-z0-9])",
    "WEBRIP": r"(?<![a-z0-9])web[ ._-]?rip(?![a-z0-9])",
}
AUDIO = {
    "Dolby Atmos": r"(?<![a-z0-9])(?:dolby[ ._-]*atmos|atmos)(?![a-z])",
    "DTS:X": r"(?<![a-z0-9])dts[ :._-]*x(?![a-z])",
    "Dolby TrueHD": r"(?<![a-z0-9])(?:dolby[ ._-]*)?true[ ._-]*hd(?![a-z])",
    "DTS-HD Master Audio": r"(?<![a-z0-9])dts[ ._-]*hd[ ._-]*(?:ma|master[ ._-]*audio)(?![a-z])",
    "Dolby Digital Plus": r"(?<![a-z0-9])(?:ddp|dd\+|dolby[ ._-]*digital[ ._-]*plus|e[ ._-]?ac[ ._-]?3)(?![a-z])",
    "7.1": r"(?<![0-9])(?:7[ ._-]1|8ch)(?![0-9]|[ ._-][24](?![0-9]))",
    "5.1": r"(?<![0-9])(?:5[ ._-]1|6ch)(?![0-9]|[ ._-][24](?![0-9]))",
}
SERVICE_SHORT = {"Real-Debrid":"RD","AllDebrid":"AD","TorBox":"TB","Premiumize":"PM","Debrid-Link":"DL","EasyDebrid":"ED"}
# ISO 639-3 aliases plus a few commonly used alternatives; bare two-letter codes
# need a language marker to avoid matching ordinary words in movie titles.
LANG_CODES = dict(x.split(":") for x in (
    "PT:por|pt-br EN:eng JA:jpn ZH:zho|chi|cmn RU:rus AR:ara ES:spa "
    "FR:fra|fre DE:deu|ger IT:ita KO:kor HI:hin BN:ben PA:pan MR:mar "
    "GU:guj TA:tam TE:tel KN:kan ML:mal TH:tha VI:vie ID:ind TR:tur "
    "HE:heb FA:fas|per UK:ukr EL:ell|gre LT:lit LV:lav ET:est PL:pol "
    "CS:ces|cze SK:slk|slo HU:hun RO:ron|rum BG:bul SR:srp HR:hrv "
    "SL:slv NL:nld|dut DA:dan FI:fin SV:swe NO:nor MS:msa|may"
).split())


def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "badge"


def token(pattern):
    """Convert a regex for an exact metadata value into a bounded text match."""
    if pattern.startswith("^") and pattern.endswith("$"):
        pattern = pattern[1:-1]
    return r"(?<![a-z0-9])(?:" + pattern + r")(?![a-z0-9])"


def language_rule(b):
    label, p = b["label"], b["match"]
    m = re.search(r"(Dublado|Legendado) ([A-Z]{2})", p)
    if not m:
        # Preserve unfamiliar upstream language patterns for literal line matching.
        return "subtitles" if "subtitle" in label.lower() else "languages", p
    kind, code = m.groups()
    sub = kind == "Legendado"
    name = label.split(" · ")[-1] if " · " in label else "Portuguese" if code == "PT" else ""
    aliases = [re.escape(name)] if name else []
    aliases += [re.escape(x) for x in LANG_CODES.get(code, "").split("|") if x]
    if code == "PT":
        aliases += ["Portugu[eê]s", "Brazilian[ ._-]*Portuguese"]
    lang = token("|".join(aliases + [code]))
    marker = r"(?:subs?|subtitles?|subtitle[ ._-]*languages?|legendado|legendas?)" if sub else r"(?:audio|dubbed|dublado|dub|audio[ ._-]*languages?|languages?|faixa)"
    # Preserve the original meaning when AIOStreams markers are exposed. Also
    # recognize explicit language labels on ordinary stream descriptions.
    near = r"[ \t:._=·|\[\]()-]{0,8}"
    reverse_near = r"[ \t._-]{0,3}"
    explicit = token(marker) + near + lang + "|" + lang + reverse_near + token(marker)
    if not sub and aliases:
        # Full names/three-letter identifiers are common release tags. Suppress
        # this fallback on a line that explicitly indicates the same subtitles.
        subtitle = token(r"subs?|subtitles?|legendado|legendas?")
        full = token("|".join(aliases))
        explicit += r"|^(?![^\r\n]*(?:" + subtitle + near + lang + "|" + lang + reverse_near + subtitle + r"))[^\r\n]*?" + full
    return ("subtitles" if sub else "languages"), "(?:" + p + "|" + explicit + ")"


def translate(b):
    p, label, f, g = b["match"], b["label"], set(b["fields"]), b.get("group")
    if "seMatched" in f:
        group, p = language_rule(b)
    elif "rseMatched" in f:
        group = "audio-channels" if g == "ch" else "audio-codec"
        if label in AUDIO:
            p = AUDIO[label] + "|" + p
    elif "resolution" in f:
        group, p = "resolution", token(p)
    elif "quality" in f:
        group, p = "source", SOURCE_PATTERNS.get(label, token(p))
    elif "encode" in f:
        group, p = "video-codec", token(p)
    elif "service" in f:
        group = "services"
        alias = re.sub(r"[-. _]+", "[ ._-]*", label)
        p = token(p) + "|" + token(alias)
        if label in SERVICE_SHORT:
            short = SERVICE_SHORT[label]
            p += r"|\[" + short + r"(?=[\s+\]-])[^\r\n\]]*\]|(?<![a-z0-9])" + short + r"\+"
    elif f & {"addon", "indexer"}:
        group = "addons"
        # The original DS abbreviation is indexer-only; avoid a loose text match.
        if f == {"indexer"} and p == "^DS$":
            p = r"(?:^\s*DS\s*$|\bindexer[ \t:=]+DS\b|\[DS\])"
        elif label in {"Library", "Comet", "Meteor", "Orion", "Telegram"}:
            # These words can also be movie titles. Prefer an isolated line or
            # explicit source/add-on marker where possible.
            inner = p[1:-1] if p.startswith("^") and p.endswith("$") else p
            p = r"(?:^\s*(?:" + inner + r")\s*$|\b(?:addon|source|indexer)[ \t:=]+(?:" + inner + r")(?![a-z0-9])|\[(?:" + inner + r")\])"
        else:
            p = token(p)
    elif g == "ai":
        group = "processing"
        if f == {"visualTags"}:
            p = token(p)
    elif g == "hdr" or (f == {"visualTags"} and label == "SDR"):
        group = "dynamic-range"
        p = token(p) if p.startswith("^") and p.endswith("$") else p
        # Maintain the source pack's dynamic-range preference when multiple
        # tags appear on the same release line (10-bit remains independent).
        higher = {
            "HDR10+": r"\b(?:DV|DoVi|Dolby[ ._-]*Vision)\b",
            "HDR10": r"\b(?:DV|DoVi|Dolby[ ._-]*Vision)\b|\bHDR10(?:\+|[ ._-]*PLUS|P\b)",
            "HLG": r"\b(?:DV|DoVi|Dolby[ ._-]*Vision|HDR[ ._-]?10)\b|\bHDR10(?:\+|P\b)",
            "HDR": r"\b(?:DV|DoVi|Dolby[ ._-]*Vision|HDR[ ._-]?10|HLG)\b|\bHDR10(?:\+|P\b)",
        }.get(label)
        if higher:
            p = r"^(?![^\r\n]*(?:" + higher + r"))[^\r\n]*?(?:" + p + ")"
    elif f & {"filename","editions","folderName","visualTags"}:
        group = "release" if label in {"PROPER","PACK"} else "editions"
        if f == {"editions"}:
            p = token(p)
    else:
        raise ValueError(f"Unrecognized fields for {label}: {sorted(f)}")
    # Strand uses text regex. Match case-insensitively and allow anchors for
    # exact-line AIOStreams tags within multi-line release descriptions.
    p = "(?im)(?:" + p + ")"
    re.compile(p)
    return group, p


def convert(source):
    badges = source["badges"]
    if not isinstance(badges, list) or not badges:
        raise ValueError("Upstream did not return a nonempty badge pack")
    filters, used, groups = [], set(), {}
    for b in badges:
        if not all(isinstance(b.get(k), str) and b[k] for k in ("label","match","image")):
            raise ValueError("Missing badge label, image or regex")
        if urlsplit(b["image"]).scheme != "https" or not urlsplit(b["image"]).netloc:
            raise ValueError("Unexpected non-HTTPS image URL")
        if not isinstance(b.get("fields"), list) or not b["fields"]:
            raise ValueError("Missing badge match fields")
        group, p = translate(b)
        gid = "cinema-" + group
        fid = gid + "-" + slug(b["label"])
        # Stable identifiers even when an upstream alias shares a label.
        if fid in used:
            fid += "-" + hashlib.sha256(("\x00".join(b["fields"])+"\x00"+b["match"]).encode()).hexdigest()[:10]
        if fid in used:
            raise ValueError("Duplicate filter")
        used.add(fid)
        groups[gid] = dict(id=gid, name="Cinema · " + GROUPS[group],
                           color=CLEAR, borderColor=CLEAR, isExpanded=group not in {"languages","subtitles"})
        # Use Strand native resolution names to suppress duplicate text badges.
        display_name = b["label"] + "p" if group == "resolution" and b["label"] in {"1440", "1080", "720", "576", "480"} else b["label"]
        filters.append(dict(id=fid, groupId=gid, name=display_name, pattern=p,
                            imageURL=b["image"], tagColor=CLEAR, borderColor=CLEAR,
                            textColor=CLEAR, tagStyle="filled and bordered",
                            isEnabled=True,
                            type="filter"))
    assert filters and len(filters) == len(badges)
    # Cinema does not currently provide basic Dolby Digital (AC-3) artwork.
    # Supplement it with the transparent logo from Kingsize Fusion Badges.
    # Name it DD to suppress Strand's native DD badge, without claiming DD+.
    if not any(f["groupId"] == "cinema-audio-codec" and f["name"].lower() in
               {"dd", "dolby digital", "dolby digital (ac3)", "ac3", "ac-3"} for f in filters):
        index = next((i for i, f in enumerate(filters) if f["id"] == "cinema-audio-codec-dolby-digital-plus"), None)
        if index is not None:
            pattern = r"(?im)(?:\bDD(?:(?![a-z0-9+]|\s*\+)|(?=[257][._][01](?![0-9])))|\bDolby[ ._-]*Digital(?![ ._-]*(?:Plus|\+))(?![a-z0-9])|(?<![a-z0-9])(?<!e[ ._-])AC[ ._-]?3(?![a-z0-9]))"
            compiled = re.compile(pattern)
            assert all(compiled.search(x) for x in ("DD", "DD5.1", "AC-3", "Dolby Digital"))
            assert not any(compiled.search(x) for x in ("DD+", "DDP", "E-AC-3", "EAC3", "Dolby Digital Plus"))
            filters.insert(index + 1, dict(filters[index], id="cinema-audio-codec-dolby-digital", name="DD",
                            pattern=pattern,
                            imageURL="https://raw.githubusercontent.com/kingsizew/badges/main/badge-images/audio/dolby-digital.png?rev=cccc2d6ee532"))
    # Local Plexify provider is added directly to Strand, not via AIOStreams.
    # Match its visible provider name when Strand exposes it to custom filters.
    if not any(f["name"].lower() == "plexify" for f in filters):
        gid = "cinema-addons"
        if gid not in groups:
            groups[gid] = dict(id=gid, name="Cinema · " + GROUPS["addons"],
                               color=CLEAR, borderColor=CLEAR, isExpanded=True)
        pattern = r"(?im)(?:(?<![a-z0-9])(?:Plexify|silo-jellyfin|nimrod[.]to)(?![a-z0-9]))"
        re.compile(pattern)
        badge = dict(id="cinema-addons-plexify", groupId=gid, name="Plexify",
                     pattern=pattern,
                     imageURL="https://raw.githubusercontent.com/Fofer/aiostreams-badges/main/assets/plexify.png",
                     tagColor=CLEAR, borderColor=CLEAR, textColor=CLEAR,
                     tagStyle="filled and bordered", isEnabled=True, type="filter")
        index = next((i + 1 for i, f in enumerate(filters) if f["id"] == "cinema-addons-penguplay"), len(filters))
        filters.insert(index, badge)
    return dict(filters=filters, groups=list(groups.values()))


def write_json(path, obj):
    value = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != value:
        path.write_text(value, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="Local upstream fixture (skip network)")
    parser.add_argument("--directory", type=Path, default=Path("."))
    parser.add_argument("--status", action="store_true", help="Record last successful sync week")
    args = parser.parse_args()
    if args.input:
        data = args.input.read_bytes()
    else:
        req = Request(SOURCE, headers={"Accept":"application/json","User-Agent":"Fofer/aiostreams-badges-sync"})
        with urlopen(req, timeout=45) as r:
            data = r.read(5_000_001)
        if len(data) > 5_000_000:
            raise ValueError("Unexpectedly large upstream response")
    source = json.loads(data)
    converted = convert(source)
    dest = args.directory
    dest.mkdir(parents=True, exist_ok=True)
    write_json(dest/"badges.json", source)
    write_json(dest/"strand-badges.json", converted)
    if args.status:
        date = datetime.datetime.now(datetime.timezone.utc).date()
        yr, week, _ = date.isocalendar()
        write_json(dest/"sync-status.json", {"source": SOURCE, "lastSuccessfulSyncWeek": f"{yr}-W{week:02d}",
                    "sourceBadgeCount": len(source["badges"]), "strandFilterCount": len(converted["filters"])})
    print(f"Converted {len(converted['filters'])} filters across {len(converted['groups'])} groups")

if __name__ == "__main__":
    main()
