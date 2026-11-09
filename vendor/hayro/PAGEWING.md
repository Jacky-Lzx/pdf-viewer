# Pagewing renderer patch

Source: crates.io `hayro` 0.8.0, https://github.com/LaurenzV/hayro.
Upstream MIT and Apache-2.0 licenses are retained alongside the source.

Pagewing vendors only this renderer crate because its renderer and outline cache
are private and upstream `RenderSettings` has no glyph weight option.
The interpreter, font parsing, and other dependencies remain registry packages.

Local changes are in `src/lib.rs`, `src/glyph.rs`, `src/link_border.rs`, and
`src/link_text.rs`:

- Add a default-off `RenderSettings::text_embolden` in the range 0–1.
- Expand filled outline glyphs by a round border (up to 0.025 em per edge).
  Merge the border with the original fill using matching nonzero winding,
  preserving glyph opacity and paint without an additional compositing pass.
- Include weight in outline cache keys so caches can be reused across settings.
- Expose `RenderCache::clear_text_weight_cache` to bound expanded-outline memory
  when the reader changes weight interactively, retaining original/font caches.
- Add `RenderCache::with_interpreter_cache` so rendering and text extraction
  share the same PDF's parsed fonts and objects instead of keeping two copies.
- Leave stroke-only/invisible text, Type 3 glyphs, text clipping outlines, images,
  and ordinary vector graphics unchanged.
- Add default-off `RenderSettings::link_text_colors`. Build a bounded index of
  visible Link rectangles or QuadPoints in output coordinates, and recolor each
  outline glyph whose center falls within a region. Preserve source opacity,
  blending, clipping, unlinked text, paths, images, Type 3 and pattern-filled
  text. Masks and pattern child renderers have no link index. Reuse annotation
  colors, falling back to blue when absent or transparent. Does not edit PDF
  contents or the font outline cache. Coverage and fixtures live in Pagewing's
  `src/document/link_text_tests.rs` and `tests/fixtures/link-text.pdf`.
- Add default-off `RenderSettings::link_borders` to draw fallback Link annotation
  borders when no `AP` appearance dictionary is
  present. Honor `C`, `Border`, and `BS` (solid, dashed, underline), zero-width
  and transparent borders, and Hidden/NoView flags. Draw within the page crop
  using the same transform as page contents, including viewport tiles. Existing
  appearances remain owned by the interpreter. Regression tests live in
  `src/document/link_borders_tests.rs` in the Pagewing repository.

Configuration and render regression coverage lives in Pagewing's `src/config.rs`,
`src/document.rs`, and `src/worker.rs`. Keep the zero text-weight path
pixel-identical with matching link settings when updating this copy; remove
the patch when upstream offers equivalent APIs.
