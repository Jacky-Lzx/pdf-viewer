Vendored from hayro-interpret 0.8.0 (crates.io).

Pagewing adds `InterpreterSettings::hidden_annotations` to omit raw /Annots slots before interpreting appearance streams. Slots count every raw entry, including malformed entries, matching the comment reader. The default empty list preserves upstream behavior.
