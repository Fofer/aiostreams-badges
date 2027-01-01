# Cinema Badges mirror for Strand

The icons, original badge definitions and artwork are by [Prokyro](https://github.com/Prokyro/aiostreams-selos). This repository mirrors the [Cinema Badges community feed](https://community.aiostreams.org/s/byefpf2tvs) and converts its badge rules for a different player.

## Import URLs

- **Strand:** https://raw.githubusercontent.com/Fofer/aiostreams-badges/main/Prokyro-Cinema-Badges.json
- **Original AIOStreams format:** https://raw.githubusercontent.com/Fofer/aiostreams-badges/main/badges.json

The Strand file uses its filters/groups schema. Original badge images remain at the artist's URLs. Extra Dolby Digital, AAC and stereo artwork comes from [Kingsize Fusion Badges](https://github.com/kingsizew/badges); the local Plexify icon is hosted here. Native Strand aliases and provider-last ordering are maintained in the converter. The Strand language display is compact: the existing English-audio artwork when English is reported, a red-slash EN badge when non-English audio is reported without English, and no audio-language badge when the language is unknown. English subtitle artwork appears only when English audio is not reported and the source explicitly reports English subtitles. Raw source descriptions and formatter-generated language flags are independent of these badges. AIOStreams matches structured fields and stream expressions, while Strand uses regular expressions on source text. The translation is approximate: tags can only match if relevant evidence is present in the source text, and some matches (especially languages, editions, service and add-on names) may differ. Importing a file in Strand may require another import to pick up subsequent changes.

## Updates

The Sync Cinema badges GitHub Actions workflow fetches the community feed weekly on Sundays at 10:17 UTC and rebuilds the JSON files, keeping the original `strand-badges.json` URL available. It validates the input before updating any file, preserves the prior files on a failed download/conversion, and commits only changed output. The status file records the most recent successful ISO week so the repository does not become inactive when the upstream pack is unchanged. You can also run the workflow manually from Actions.

