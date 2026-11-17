# Pagewing winit patch

Based on crates.io winit 0.30.13 (upstream licenses retained).

In `src/platform_impl/macos/view.rs`, forward `flagsChanged:` events to
`NSTextInputContext.handleEvent` while IME is allowed. FeatherInput recognizes
right-Control taps through these events; upstream only updates the application's
modifier state. Always update that state after forwarding, even if IME handles
the event. With no active text editor, retain upstream behavior.

Native acceptance: focus a search or comment editor with FeatherInput selected,
tap right Control and type in both modes. Check repeated taps, Ctrl shortcuts,
and modifier releases after leaving the editor. Synthetic egui IME tests do not
verify delivery to InputMethodKit.
