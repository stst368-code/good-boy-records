# Caption recipes and component library

In Writing → Captions, choose a genre root. The root stays fixed until you clear the caption or open another one. The reference selectors and Component library follow that root and the Official, Custom or Both filter. Expand an entry to see its original context. Choose Needs review to inspect uncertain terms, additional layers or empty fields.

The current page still edits text. The recipe API is available for the visual editor. Saving through the existing text editor does not infer a recipe from the prose.

## Catalogue

[Inventory by root](Caption-Inventory.md) records the initial extraction. Studio builds its live index on demand from `_references/styles.csv` and the complete source texts. It caches results by catalogue rows and file metadata. No migration or separate service is required. Only MiniMax rows count as official. Custom and locally generated templates share the Custom filter. A term can appear in both.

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
| GET | `/caption-components` | Require `root`. Accept `source=official\|custom\|both`, `q`, `kind`, `offset` and `limit`. The response includes available kinds and counts. |
| GET | `/caption-components` | Add `component=<id>` for source examples or `review=true` for the review queue. |
| POST | `/caption-recipes/preview` | Submit a recipe to get the three sections, field values, word count, empty fields and selected components. |
| POST | `/caption-recipes` | Submit `recipe`, a fresh 32-character lowercase hex `request_id` and an optional `version`. Retry with the same body. |
| POST | `/caption-recipes/{id}` | Submit `recipe` and the current revision hash in `expected`. A revision keeps its original root. Save an official reference as a new custom recipe. |
| GET | `/caption-library/{id}` | Read `designer.recipe` and `designer.selected` with the exact caption. Use `?revision=<hash>` for a past version. Text-only versions return a null designer. |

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

Use `phrases` to add original sentences under their own field names, for example IDs from `phrase.imagery` under `imagery`. Use `notes` for additional wording. Basic Attributes is generated from the structured settings. Preview leaves unspecified fields empty. It does not invent a complete arrangement.

Recipes create reusable custom captions. Studio keeps the design and selected source examples in the local caption history alongside the rendered revision. The history directory is ignored by Git. Copying the caption text alone will not transfer the editable recipe to another machine.
