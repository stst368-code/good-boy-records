# Lyric alignment

GBR aligns the complete supplied lyrics; their IDs, text, source lines and order are authoritative. Recognition provides coarse anchors. Known-text refinement then works in bounded, non-overlapping windows for each language and vocal lane, combining multiple source lines for context. Lead and backing vocals may overlap; words within either lane remain in source order.

A fresh alignment discards old automatic guesses and preserves checked timings. Isolated repeated common words cannot become trusted recognition anchors. Contradictory automatic timestamps are discarded and shown as estimates between consistent neighbours; they do not reorder the words. A checked timing conflict produces an actionable error instead of silently moving a human correction.

The Studio host applies the same timing checks to local and LAN worker results and reads older automatic sidecars through the guard without rewriting them. Saved lyric corrections and approved manual lyric-edit sidecars are not migrated or retimed.

After updating, pull main and restart GBR. If a second PC performs alignment, update and restart its processing worker too. No dependency or model reinstall is required for this ordering fix. Run lyric alignment again on affected tracks to obtain new timings; checked words remain fixed. Old saved timeline edits remain as saved until a new alignment is explicitly loaded. Loading timings also rechecks them against the current draft’s checked edits and vocal lanes, including corrections made after that alignment ran. A conflicting automatic timestamp becomes an estimate; the merge preview does not save a version or queue another worker.

This fixes mapping and timestamp order. It cannot guarantee an exact audible word position when vocals differ from the supplied lyrics, overlap heavily, or the model cannot recognize a language. Uncertain words stay estimated, and manual checked corrections provide boundaries for the next refinement pass.
