# Caption recipes and component library

In **Writing → Captions**, choose a genre root to start. The root locks for that caption. **New caption** lets you choose another. **Open caption** loads a catalogue entry or a past version in the same designer. Clicking a caption name in Generation also opens the designer. Existing generation jobs retain their frozen input.

1. Choose **Official**, **Custom** or **Both**. The filter changes the available choices and keeps your selections. Expand a component for examples and rated recordings. Choose **Needs review** to inspect uncertain matches.
2. Set a fixed BPM or range, key, scale and metre. Add primary or secondary instruments, voices and arrangement sections. Use the arrows or drag a card heading to reorder cards within a group. Each passage can refer to instruments already selected.
3. Use the library’s plus button to add a component. Voice attributes, playing techniques and grooves go to the last corresponding card. Use the selectors on a specific card for finer control. Original phrases go to the appropriate caption field.
4. Review the full caption as you work. Direct edits survive changes to other lines. When changes overlap, compare the new render with your text and choose which to keep before saving. On phones, use **Preview & save** to jump to the text.
5. Save a reusable custom caption or a revision. Official templates are read-only. Saving a copy keeps their source intact. To restore an older custom version, open it and save a revision. Version notes belong to the selected revision.

When a caption has no saved recipe, Studio keeps the original wording and recognises explicit tempo, key, scale and metre settings. The cards show original wording and add new detail. Edit existing prose in the full caption. **Instrumental** replaces the vocal section with an instrumental direction after confirmation. Source text remains in the recipe.

On first launch with a legacy caption catalogue, Studio copies the old index into the ignored `.caption-history` directory before removing the `song_id` column. Template IDs, paths, revision notes, text and recording history stay in place. An unfinished catalogue write defers the file migration. Generation ignores former restrictions immediately.

## Catalogue

[Inventory by root](Caption-Inventory.md) records the initial extraction. Studio builds its live index on demand from `_references/styles.csv` and the complete source texts. It caches results by catalogue rows and file metadata. Only MiniMax rows count as official. Custom and locally generated templates share the Custom filter. A term can appear in both.

The extractor keeps the field and sentence, template ID, path, origin and revision for each occurrence. Matching is based on a vocabulary and rules for context. Unknown wording stays in the source text. Review flags are suggestions for editorial work, not corrections to the originals. To correct general recognition, edit `_gbr_writing/caption_terms.py` or the context rules in `caption_components.py`. Source edits refresh on the next lookup. Restart Studio after vocabulary changes.

For a standalone index, run this from the repository root with Python 3.11 or newer.

```powershell
py -3 -m _01_writing._gbr_writing.caption_components .\caption-export
```

The export contains an index and a JSON document per root. Each evidence tuple points to the template ID, field and zero-based sentence index. For catalogue evidence, the index selects a style column. No audio or song assignments are needed.

## Studio API

All routes use the existing Studio writing access controls and the `/api/writing` prefix.

| Method | Path | Purpose |
|---|---|---|
| GET | `/caption-roots` | Current roots and template counts by source |
| GET | `/caption-palette` | Return component and phrase choices for one root and source filter. |
| GET | `/caption-components` | Require `root`. Accept `source=official\|custom\|both`, `q`, `kind`, `offset` and `limit`. The response includes available kinds and counts. |
| GET | `/caption-components` | Add `component=<id>` for source examples or `review=true` for the review queue. |
| POST | `/caption-recipes/preview` | Submit a recipe to get the three sections, field values, word count, empty fields, selected components, historical co-occurrence, observed tempo ranges and nearest template. |
| POST | `/caption-recipes` | Submit `recipe`, a fresh 32-character lowercase hex `request_id` and an optional `version`. Retry with the same body. |
| POST | `/caption-recipes/{id}` | Submit `recipe` and the current revision hash in `expected`. A revision keeps its original root. Save an official reference as a new custom recipe. |
| GET | `/caption-library/{id}` | Read `designer.recipe` and `designer.selected` with the exact caption. Use `?revision=<hash>` for a past version. Text-only versions return a null designer. |

The tempo sliders are editable independently of the observed root, style and combined-tag ranges. Exact numeric controls allow 1–999 BPM. Compatibility uses both reference sources and compares each candidate to the other selected tags. Red means no observed joint occurrence, and a small reference sample is not proof of musical incompatibility. The nearest neighbor is a complete saved template in the same root, ranked by selected component overlap (style has extra weight) and tempo distance. Playback chooses the highest latest overall rating among locally available takes that used the exact caption, including verified template provenance where the caption text is missing.

The recipe root supplies the genre. Component IDs include the root, category and normalised label. Changing filters preserves existing selections. The preview resolves all IDs against the chosen root, rejects foreign IDs and preserves the order of singers, instruments and passages. Fixed tempo takes a single `bpm`. A range also takes an inclusive `upper`. Key, scale and meter can be left unspecified.

Example preview body using the folk catalogue

```json
{
  "root": "Contemporary Folk & Acoustic",
  "tempo": {"mode": "range", "bpm": 116, "upper": 124},
  "key": "C",
  "scale": "minor",
  "singers": [{
    "role": "lead",
    "gender": "af9e5cd944b6ec73c3858d94",
    "register": "70f7fd78aa01c5ae3516f4f1",
    "timbre": ["0a25115a55af40bd3ca31daa"],
    "delivery": ["0f2f2c9d7e7e434d4acdacfd"]
  }],
  "instruments": [{
    "instrument": "f26a2260dea1236de197b907",
    "role": "primary",
    "techniques": ["bb651dbf2c8bb11844acde6a"],
    "enters": "7bf7a31a8a9cce72577e4bcd"
  }],
  "arrangement": [{
    "section": "9a308040f31558e507fd6c06",
    "direction": "Switch from fingerpicking to soft strumming beneath the vocal."
  }]
}
```

For existing prose supply `source_text` in the recipe. A save or revision can include `edited_caption` alongside `recipe` to store direct edits with the design.

Use `phrases` to add original sentences under their own field names, for example IDs from `phrase.imagery` under `imagery`. Use `notes` for additional wording. Basic Attributes is generated from the structured settings. Preview leaves unspecified fields empty. It does not invent a complete arrangement.

Recipes create reusable custom captions. Studio keeps the design and selected source examples in the local caption history alongside the rendered revision. The history directory is ignored by Git. Copying the caption text alone will not transfer the editable recipe to another machine.


## Paste / Import Caption

Paste text in the designer toolbar or beside Live caption. The preview detects an
unambiguous root (or asks for one), then scans only the selected root/catalogue.
Green marks exact mapped values; amber marks aliases, spelling candidates,
ambiguous or structurally unassignable matches; red marks unmatched wording.
No catalogue writes occur during parsing. Confirm any proposed custom component
explicitly; reusable components are saved in `_references/custom-components.json`
and are available in the custom/both palette. Such a confirmed catalogue addition
persists independently of applying/cancelling the import.

The import stores the raw pasted source, original field offsets, mapped spans
and the baseline card rendering in the existing recipe JSON. Live caption uses
canonical headings, including missing sections, while preserving unmapped text.
Changing cards replaces mapped material in affected fields and retains unmatched
text; the original is recoverable from the preview. Undo import restores the
previous draft and selections before saving. Direct edits to live caption
continue to use the existing overlapping-edit conflict workflow.
