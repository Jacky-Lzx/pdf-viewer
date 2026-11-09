use super::*;

fn fixture() -> Pdf {
    Pdf::new(include_bytes!("../../tests/fixtures/link-text.pdf").to_vec()).unwrap()
}

fn edited(change: impl FnOnce(&mut lopdf::Document, lopdf::ObjectId)) -> Pdf {
    let mut document =
        lopdf::Document::load_mem(include_bytes!("../../tests/fixtures/link-text.pdf")).unwrap();
    let page = document.get_pages()[&1];
    change(&mut document, page);
    let mut bytes = Vec::new();
    document.save_to(&mut bytes).unwrap();
    Pdf::new(bytes).unwrap()
}

fn render(pdf: &Pdf, enabled: bool) -> eframe::egui::ColorImage {
    rasterize_pixels_with_settings(
        pdf,
        &RenderCache::new(),
        0,
        800,
        &RenderSettings {
            link_text_colors: enabled,
            ..Default::default()
        },
    )
    .unwrap()
}

fn rgb(image: &eframe::egui::ColorImage, x: usize, y: usize) -> [u8; 3] {
    let [r, g, b, _] = image.pixels[y * image.size[0] + x].to_array();
    [r, g, b]
}

fn close_color(actual: [u8; 3], expected: [u8; 3]) {
    // The CPU rasterizer can round a premultiplied/antialiased channel by one.
    assert!(
        actual
            .into_iter()
            .zip(expected)
            .all(|(a, b)| a.abs_diff(b) <= 1),
        "{actual:?} != {expected:?}"
    );
}

#[test]
fn linked_glyphs_change_color_without_coloring_their_neighbors_paths_or_background() {
    let pdf = fixture();
    let colored = render(&pdf, true);
    let original = render(&pdf, false);
    let mut changed = [0; 6];
    for y in 0..600 {
        for x in 0..800 {
            let before = rgb(&original, x, y);
            let after = rgb(&colored, x, y);
            if after
                .into_iter()
                .zip(before)
                .all(|(a, b)| a.abs_diff(b) <= 1)
            {
                continue;
            }
            assert_ne!(before, [255; 3], "background changed at {x},{y}");
            let region = match (x, y) {
                (156..230, 70..130) => {
                    close_color(after, [255, before[1], before[2]]);
                    0
                }
                (236..296, 70..130) => {
                    close_color(after, [before[0], 255, before[2]]);
                    1
                }
                (78..240, 160..210) => {
                    assert!(after[2] > after[0]);
                    2
                }
                (78..260, 240..290) => {
                    close_color(after, [255, before[1], before[2]]);
                    3
                }
                // Whole glyphs are colored; a serif can overhang a quad edge.
                (78..170 | 242..310, 320..370) => {
                    close_color(after, [255, before[1], before[2]]);
                    4
                }
                (78..260, 430..480) => {
                    close_color(after, [before[0], before[1], 255]);
                    5
                }
                _ => panic!("unlinked glyph changed at {x},{y}: {before:?} -> {after:?}"),
            };
            changed[region] += 1;
        }
    }
    assert!(changed.iter().all(|count| *count > 100), "{changed:?}");
    // A black vector square lies inside the first link annotation.
    assert_eq!(rgb(&colored, 162, 125), [0; 3]);
    // No rectangular annotation borders are drawn by default.
    assert_eq!(rgb(&colored, 156, 80), [255; 3]);
}

#[test]
fn hidden_links_are_ignored_and_invalid_entries_do_not_hide_later_links() {
    let original = render(&fixture(), false);
    for flag in [2, 32] {
        let pdf = edited(|document, page| {
            let annotations = document
                .get_object_mut(page)
                .unwrap()
                .as_dict_mut()
                .unwrap()
                .get_mut(b"Annots")
                .unwrap()
                .as_array_mut()
                .unwrap();
            for annotation in annotations {
                annotation.as_dict_mut().unwrap().set("F", flag);
            }
        });
        assert_eq!(render(&pdf, true).pixels, original.pixels);
    }
    let pdf = edited(|document, page| {
        let annotations = document
            .get_object_mut(page)
            .unwrap()
            .as_dict_mut()
            .unwrap()
            .get_mut(b"Annots")
            .unwrap()
            .as_array_mut()
            .unwrap();
        annotations.insert(0, lopdf::Object::Null);
        annotations.insert(1, lopdf::Object::Reference((999, 0)));
    });
    assert_eq!(render(&pdf, true).pixels, render(&fixture(), true).pixels);
}

#[test]
fn link_colors_survive_intrinsic_rotation_crop_zoom_and_reader_tiles() {
    let settings = RenderSettings {
        link_text_colors: true,
        ..Default::default()
    };
    for intrinsic in [0, 90, 270] {
        let pdf = edited(|document, page| {
            let page = document
                .get_object_mut(page)
                .unwrap()
                .as_dict_mut()
                .unwrap();
            page.set("Rotate", intrinsic);
            page.set(
                "CropBox",
                vec![10.into(), 10.into(), 390.into(), 290.into()],
            );
            page.set("UserUnit", 2);
        });
        let cache = RenderCache::new();
        let (w, h) = pdf.pages()[0].render_dimensions();
        for scale in [0.5, 2.0] {
            let pixmap = hayro::render(
                &pdf.pages()[0],
                &cache,
                &InterpreterSettings::default(),
                &settings,
                &PixmapSettings {
                    x_scale: scale,
                    y_scale: scale,
                    bg_color: WHITE,
                },
            );
            let full = Bitmap {
                size: [pixmap.width() as usize, pixmap.height() as usize],
                rgba: pixmap
                    .take_rgba8(hayro::vello_cpu::peniko::ImageAlphaType::AlphaPremultiplied),
            };
            assert!(
                full.rgba
                    .as_chunks::<4>()
                    .0
                    .iter()
                    .any(|p| p[0] == 255 && p[1] < 200 && p[2] < 200)
            );
            for rotation in 0..4 {
                let pixels =
                    rasterize_pixels_with_settings(&pdf, &cache, 0, (w * scale) as u32, &settings)
                        .unwrap();
                assert_eq!(bytemuck::cast_slice::<_, u8>(&pixels.pixels), full.rgba);
                let rotated = crate::bitmap::rotate(
                    Bitmap {
                        size: full.size,
                        rgba: full.rgba.clone(),
                    },
                    rotation,
                );
                let dimensions = if rotation % 2 == 0 { [w, h] } else { [h, w] };
                let key = RenderKey {
                    page: 0,
                    width: (w * scale) as u32,
                    rotation,
                    night: false,
                    tile: None,
                };
                let tile = Tile {
                    scale_bits: scale.to_bits(),
                    x: 3,
                    y: 5,
                    size: [
                        ((dimensions[0] * scale) as u16 - 8).min(256),
                        ((dimensions[1] * scale) as u16 - 10).min(256),
                    ],
                };
                let cropped =
                    rasterize_tile_with_settings(&pdf, &cache, key, tile, &settings).unwrap();
                let width = usize::from(tile.size[0]);
                for y in 0..usize::from(tile.size[1]) {
                    for x in 0..width {
                        let actual = cropped.pixels[y * width + x].to_array();
                        let expected =
                            &rotated.rgba[((y + 5) * rotated.size[0] + x + 3) * 4..][..4];
                        assert!(
                            actual
                                .iter()
                                .zip(expected)
                                .all(|(a, b)| a.abs_diff(*b) <= 1),
                            "intrinsic {intrinsic}, rotation {rotation}, scale {scale}, {x},{y}: {actual:?} != {expected:?}"
                        );
                    }
                }
            }
        }
    }
}
