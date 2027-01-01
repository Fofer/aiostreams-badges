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
# Canonical metadata aliases shared by the normal and supplemental badges.
DV_PATTERN = r"(?<![a-z0-9])(?:dv|dovi|dolby[ ._-]*vision|dvhe|dvh1|dvav|dva1)(?![a-z0-9])"
DD_PATTERN = r"(?<![a-z0-9])(?:dd(?![ ._-]*(?:\+|plus\b))(?:(?![a-z0-9])|(?=[257][._][01](?![0-9])))|dolby[ ._-]*digital(?![ ._-]*(?:plus\b|\+))(?:(?![a-z0-9])|(?=[257][._][01](?![0-9])))|(?<!e[ ._-])ac[ ._-]?3(?![ \t]*,[ \t]*e[ ._-]?ac[ ._-]?3\b)(?:(?![a-z0-9])|(?=[257][._][01](?![0-9]))))"
AAC_PATTERN = r"(?<![a-z0-9])(?:aac|qaac|heaac|mp4a)(?:(?![a-z0-9])|(?=[257][._][01](?![0-9])))"
STEREO_PATTERN = r"(?<![0-9])(?:2[ ._-]0(?:[ ._-]?(?:ch|channels?))?|2[ ._-]?(?:ch|channels?)|(?<![a-z0-9])stereo)(?![a-z0-9]|[._][0-9]|\s*(?:[kmgt]i?b(?:ps)?|[kmgt]b/s|fps|khz|hz)\b)"
# Custom rules for translating metadata-specific tokens into text patterns.
SOURCE_PATTERNS = {
    "REMUX": r"(?<![a-z0-9])(?:remux|bdremux)(?![a-z0-9])",
    "Blu-ray Disc": r"(?<![a-z0-9])(?:blu[ ._-]?ray|b[dr][ ._-]?rip)(?![a-z0-9])",
    "WEB-DL": r"(?<![a-z0-9])web[ ._-]?dl(?![a-z0-9])",
    "WEBRIP": r"(?<![a-z0-9])web[ ._-]?rip(?![a-z0-9])",
}
AUDIO = {
    "Dolby Digital": DD_PATTERN, "Dolby Digital (AC3)": DD_PATTERN, "DD": DD_PATTERN, "AC3": DD_PATTERN, "AC-3": DD_PATTERN,
    "AAC": AAC_PATTERN, "2.0": STEREO_PATTERN,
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


# Language metadata is not guaranteed to contain every track. The negative
# indicator therefore means "no English audio reported", not "impossible
# to play in English". Match explicit audio lists, not arbitrary title words.
AUDIO_MARKER = r"(?:🌎|🌍|🌏|🔊|🔈|🎧|🗣️?|(?<![a-z0-9])(?:audio(?:[ ._-]+languages?)?|dubbed|dublado|dub|faixa|languages?)(?![a-z0-9]))"
SUB_MARKER = r"(?:📝|💬|💭|(?<![a-z0-9])(?:subtitles?(?:[ ._-]+languages?)?|subs?|legendado|legendas?|captions?)(?![a-z0-9]))"
LANG_SEP = r"[ \t]*[,·/|+&;][ \t]*|[ \t]+"
LANG_NEAR = r"[ \t:=·|\[\]()-]{0,12}"
CODEC = r"(?:dolby|ddp|dd\+|dd|truehd|dts|e[ ._-]?ac[ ._-]?3|ac[ ._-]?3|aac|mp4a|opus|flac|stereo|[257][._][01])"


def language_aliases(b):
    m = re.search(r"(Dublado|Legendado) ([A-Z]{2})", b["match"])
    if not m:
        return None
    kind, code = m.groups()
    name = b["label"].split(" · ")[-1] if " · " in b["label"] else "Portuguese"
    aliases = [re.escape(name)] + [re.escape(x) for x in LANG_CODES.get(code, "").split("|") if x]
    if code == "PT":
        aliases += ["Portugu[eê]s", "Brazilian[ ._-]*Portuguese"]
    if code == "HE":
        aliases += ["Hebrew"]
    return kind, code, aliases


def language_rule(b):
    # The later compact-language pass uses these recognizable original
    # metadata definitions to produce only the three relevant badges.
    label, p = b["label"], b["match"]
    return ("subtitles" if "Legendado" in p or "subtitle" in label.lower() else "languages"), p


def compact_languages(filters, badges):
    audio = {entry[1]: entry[2] for b in badges
             if "seMatched" in b["fields"]
             and (entry := language_aliases(b)) and entry[0] == "Dublado"}
    if "EN" not in audio:
        raise ValueError("Upstream English audio badge missing")
    eng = token("|".join(audio["EN"] + ["EN"]))
    foreign = token("|".join(a for code, aliases in audio.items() if code != "EN" for a in aliases + [code]))
    all_lang = "(?:" + eng + "|" + foreign + ")"
    sep = "(?:" + LANG_SEP + ")"
    def lang_list(target):
        return "(?:" + all_lang + sep + ")*" + target
    # Explicit audio/subtitle lists do not cross field boundaries. Avoid
    # bare two-letter codes outside language lists and native track labels.
    def audio_evidence(target, codes, names):
        aio = r"^Dublado (?:" + codes + r") - (?:em|sem) cache$"
        marked = AUDIO_MARKER + LANG_NEAR + lang_list(target)
        native = r"(?:^|[·|])[ \t]*" + lang_list(target) + r"[ \t]*[-–—][ \t]*" + token(CODEC)
        bare = r"^[ \t]*" + lang_list(names) + r"(?:" + sep + all_lang + r")*[ \t]*$"
        return "(?:" + "|".join((aio, marked, native, bare)) + ")"
    english_names = token("|".join(audio["EN"]))
    foreign_names = token("|".join(a for code, aliases in audio.items() if code != "EN" for a in aliases))
    en = audio_evidence(eng, "EN", english_names)
    other = audio_evidence(foreign, "|".join(code for code in audio if code != "EN"), foreign_names)
    subs = r"(?:^Legendado EN - (?:em|sem) cache$|" + SUB_MARKER + LANG_NEAR + lang_list(eng) + "|" + eng + r"[ \t]+" + SUB_MARKER + ")"
    # Anchor at the whole input to make the states mutually exclusive,
    # including where the source lists tracks on separate lines.
    no_en = r"\A(?![\s\S]*" + en + r")[\s\S]*?" + other
    en_sub = r"\A(?![\s\S]*" + en + r")[\s\S]*?" + subs
    existing = {f["id"]: f for f in filters}
    positive = dict(existing["cinema-languages-audio-english"], pattern="(?im)" + en,
                    imageURL="https://raw.githubusercontent.com/Fofer/aiostreams-badges/main/assets/english-us-emoji.png")
    negative = dict(positive, id="cinema-languages-no-english", name="No English audio reported",
                    pattern="(?im)" + no_en,
                    imageURL="https://raw.githubusercontent.com/Fofer/aiostreams-badges/main/assets/no-english-us-circle.png")
    subtitle = dict(existing["cinema-subtitles-subtitles-english"], pattern="(?im)" + en_sub)
    result = [positive, negative, subtitle]
    validate_language_patterns(result)
    return result + [f for f in filters if f["groupId"] not in {"cinema-languages", "cinema-subtitles"}]


def validate_language_patterns(filters):
    regex = [re.compile(f["pattern"]) for f in filters]
    cases = [
        ("🌎 Hebrew · Hungarian · Russian 📝 English", (False, True, True)),
        ("🌎 English · Russian 📝 English", (True, False, False)),
        ("🌍 Portuguese · English · Japanese · Hebrew", (True, False, False)),
        ("Audio: JA, EN, RU", (True, False, False)),
        ("Audio: Japanese, Russian\nSubtitles: English", (False, True, True)),
        ("Dublado HE - em cache\nDublado EN - sem cache", (True, False, False)),
        ("Jellyfin · 1625050.mkv · English - EAC3 5.1", (True, False, False)),
        ("Jellyfin · 1625050.mkv · Hungarian - EAC3 5.1", (False, True, False)),
        ("Silo · Version 1 · DDP 5.1 Atmos · 70.77 GB", (False, False, False)),
        ("The English Patient 1996 1080p", (False, False, False)),
        ("Subtitles: English, Russian", (False, False, True)),
        ("🌎", (False, False, False)),
        ("Audio: Unknown", (False, False, False)),
        ("🌎 English", (True, False, False)),
        ("Legendado EN - em cache", (False, False, True)),
    ]
    for source, expected in cases:
        actual = tuple(bool(r.search(source)) for r in regex)
        if actual != expected:
            raise ValueError(f"Language badge check failed: {source!r}: {actual} != {expected}")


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
        p = DV_PATTERN if label in {"Dolby Vision", "DV"} else (token(p) if p.startswith("^") and p.endswith("$") else p)
        # Maintain the source pack's dynamic-range preference when multiple
        # tags appear on the same release line (10-bit remains independent).
        higher = {
            "HDR10+": DV_PATTERN,
            "HDR10": DV_PATTERN + r"|\bHDR10(?:\+|[ ._-]*PLUS|P\b)",
            "HLG": DV_PATTERN + r"|\bHDR[ ._-]?10\b|\bHDR10(?:\+|P\b)",
            "HDR": DV_PATTERN + r"|\b(?:HDR[ ._-]?10|HLG)\b|\bHDR10(?:\+|P\b)",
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


def validate_audio_patterns():
    # Check aliases and common false positives on every conversion.
    examples = [
        (DV_PATTERN, ("DV", "Dolby Vision", "DoVi", "dvhe.05.06", "dvh1.08.06"),
         ("DVD", "HDR10")),
        (DD_PATTERN, ("DD", "DD5.1", "AC-3", "A_AC3", "AC35.1", "Dolby Digital"),
         ("DD+", "DDP", "E-AC-3", "EAC3", "E_AC3", "Dolby Digital Plus", "ATSC A/52B (AC-3, E-AC-3)")),
        (AAC_PATTERN, ("AAC", "AAC2.0", "HE-AAC", "mp4a", "A_AAC"),
         ("AACME",)),
        (STEREO_PATTERN, ("2.0", "AAC2.0", "2ch", "2 channels", "stereo"),
         ("2.0 GB", "2.0 MiB", "2.0 Mbps", "12.0", "2.0.1")),
    ]
    for pattern, valid, invalid in examples:
        regex = re.compile(pattern, re.I)
        if not all(regex.search(x) for x in valid) or any(regex.search(x) for x in invalid):
            raise ValueError("Badge alias validation failed: " + pattern)


def convert(source):
    validate_audio_patterns()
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
        # Match Strand's native names to replace its fallback text badges.
        display_name = b["label"] + "p" if group == "resolution" and b["label"] in {"1440", "1080", "720", "576", "480"} else b["label"]
        if group == "dynamic-range" and display_name == "Dolby Vision":
            display_name = "DV"
        if group == "audio-codec" and display_name.lower() in {"dolby digital", "dolby digital (ac3)", "ac3", "ac-3"}:
            display_name = "DD"
        if group == "audio-codec" and display_name == "Dolby Digital Plus":
            display_name = "DD+"
        filters.append(dict(id=fid, groupId=gid, name=display_name, pattern=p,
                            imageURL=b["image"], tagColor=CLEAR, borderColor=CLEAR,
                            textColor=CLEAR, tagStyle="filled and bordered",
                            isEnabled=True,
                            type="filter"))
    assert filters and len(filters) == len(badges)
    # Fill gaps in Cinema's audio artwork with transparent white Kingsize
    # Fusion Badges graphics. Insert before the next group so they precede
    # all video codec and provider badges, and keep native replacement names.
    supplements = [
        ("cinema-audio-codec", "cinema-audio-codec-dolby-digital", "DD",
         DD_PATTERN, "audio/dolby-digital.png?rev=cccc2d6ee532"),
        ("cinema-audio-codec", "cinema-audio-codec-aac", "AAC",
         AAC_PATTERN, "audio/aac.png?rev=194f7ad171f8"),
        ("cinema-audio-channels", "cinema-audio-channels-2-0", "2.0",
         STEREO_PATTERN, "channels/2-0.png?rev=a37bf826fb2c"),
    ]
    for gid, fid, name, pattern, image in supplements:
        if any(f["groupId"] == gid and f["name"].casefold() == name.casefold() for f in filters):
            continue
        last = next((i for i in range(len(filters) - 1, -1, -1) if filters[i]["groupId"] == gid), None)
        if last is None:
            raise ValueError(f"Missing group for supplemental {name}")
        pattern = "(?im)(?:" + pattern + ")"
        re.compile(pattern)
        quality = dict(filters[last], id=fid, name=name, pattern=pattern,
                       imageURL="https://raw.githubusercontent.com/kingsizew/badges/main/badge-images/" + image)
        filters.insert(last + 1, quality)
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
    filters = compact_languages(filters, badges)
    # Preserve the original Cinema order, but keep all provider filters last
    # even if a future upstream update inserts new technical badges after them.
    provider_groups = {"cinema-addons", "cinema-services"}
    filters.sort(key=lambda f: f["groupId"] in provider_groups)
    group_list = sorted(groups.values(), key=lambda g: g["id"] in provider_groups)
    return dict(filters=filters, groups=group_list)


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

