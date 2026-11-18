use super::*;

fn border_settings() -> RenderSettings {
    RenderSettings {
        link_borders: true,
        link_text_colors: false,
        ..Default::default()
    }
}

fn border_bitmap<'a>(pdf: &'a Pdf, cache: &RenderCache<'a>) -> Bitmap {
    let pixmap = hayro::render(
        &pdf.pages()[0],
        cache,
        &InterpreterSettings::default(),
        &border_settings(),
        &PixmapSettings {
            x_scale: 2.0,
            y_scale: 2.0,
            bg_color: WHITE,
        },
    );
    Bitmap {
        size: [pixmap.width() as usize, pixmap.height() as usize],
        rgba: pixmap.take_rgba8(hayro::vello_cpu::peniko::ImageAlphaType::AlphaPremultiplied),
    }
}

fn fixture(style: &str) -> Pdf {
    let invalid = if style.contains("/AP") {
        ""
    } else {
        "null 999 0 R"
    };
    let objects = [
        "<< /Type /Catalog /Pages 2 0 R >>".to_owned(),
        "<< /Type /Pages /Count 1 /Kids [3 0 R] >>".to_owned(),
        format!(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 150] /Annots [{invalid} << /Subtype /Link /Rect [40 50 120 80] {style} >>] >>"
        ),
        format!(
            "<< /Type /XObject /Subtype /Form /BBox [0 0 80 30] /Length {} >>\nstream\n{}\nendstream",
            "0 0 1 rg 0 0 80 30 re f".len(),
            "0 0 1 rg 0 0 80 30 re f"
        ),
    ];
    let mut bytes = b"%PDF-1.7\n".to_vec();
    let mut offsets = vec![0];
    for (index, object) in objects.iter().enumerate() {
        offsets.push(bytes.len());
        bytes.extend_from_slice(format!("{} 0 obj\n{object}\nendobj\n", index + 1).as_bytes());
    }
    let xref = bytes.len();
    bytes.extend_from_slice(format!("xref\n0 {}\n0000000000 65535 f \n", offsets.len()).as_bytes());
    for offset in &offsets[1..] {
        bytes.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
    }
    bytes.extend_from_slice(
        format!(
            "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n",
            offsets.len()
        )
        .as_bytes(),
    );
    Pdf::new(bytes).unwrap()
}

fn pixel(image: &eframe::egui::ColorImage, x: usize, y: usize) -> [u8; 3] {
    let [r, g, b, _] = image.pixels[y * image.size[0] + x].to_array();
    [r, g, b]
}

#[test]
fn link_border_colors_width_visibility_and_appearance_precedence() {
    for (style, expected) in [
        ("/C [1 0 0] /Border [0 0 1]", [255, 0, 0]),
        ("/C [0 1 0] /Border [0 0 1]", [0, 255, 0]),
        ("/C [0.5] /Border [0 0 1]", [128, 128, 128]),
        ("/C [1 0 1 0] /Border [0 0 1]", [0, 255, 0]),
        ("", [0, 0, 0]),
        ("/C [1 0 0] /Border [0 0 0]", [255; 3]),
        ("/C [] /Border [0 0 1]", [255; 3]),
        ("/C [1 0 0] /F 2", [255; 3]),
        ("/C [1 0 0] /F 32", [255; 3]),
        ("/C [1 0 0] /Border [0 0 2] /BS << /W 0 >>", [255; 3]),
        ("/C [0 1 0] /Border [0 0 0] /BS << /W 1 >>", [0, 255, 0]),
        ("/C [1 0 0] /AP << /N 4 0 R >>", [0, 0, 255]),
    ] {
        let pdf = fixture(style);
        let image =
            rasterize_pixels_with_settings(&pdf, &RenderCache::new(), 0, 400, &border_settings())
                .unwrap();
        assert_eq!(pixel(&image, 80, 170), expected, "{style}");
        // Borders must not cover the linked text area.
        if !style.contains("/AP") {
            assert_eq!(pixel(&image, 150, 170), [255; 3], "{style}");
        }
    }
}

#[test]
fn underline_dashes_and_disabled_annotations_use_pdf_styles() {
    let pdf = fixture("/C [1 0 0] /BS << /W 1 /S /U >>");
    let cache = RenderCache::new();
    let image = rasterize_pixels_with_settings(&pdf, &cache, 0, 400, &border_settings()).unwrap();
    assert_eq!(pixel(&image, 120, 200), [255, 0, 0]);
    assert_eq!(pixel(&image, 120, 140), [255; 3]);
    for style in [
        "/C [1 0 0] /BS << /W 1 /S /D /D [3 3] >>",
        "/C [1 0 0] /Border [0 0 1 [3 3]]",
    ] {
        let pdf = fixture(style);
        let image =
            rasterize_pixels_with_settings(&pdf, &RenderCache::new(), 0, 400, &border_settings())
                .unwrap();
        let colors: Vec<_> = (90..230).map(|x| pixel(&image, x, 140)).collect();
        assert!(colors.contains(&[255, 0, 0]));
        assert!(colors.contains(&[255; 3]));
    }
    let pixmap = hayro::render(
        &pdf.pages()[0],
        &cache,
        &InterpreterSettings {
            render_annotations: false,
            ..Default::default()
        },
        &border_settings(),
        &PixmapSettings {
            bg_color: WHITE,
            ..Default::default()
        },
    );
    assert!(
        pixmap
            .take_rgba8(hayro::vello_cpu::peniko::ImageAlphaType::AlphaPremultiplied)
            .as_chunks::<4>()
            .0
            .iter()
            .all(|p| *p == [255; 4])
    );
}

#[test]
fn link_borders_match_full_page_exports_and_rotated_viewport_tiles() {
    let pdf = fixture("/C [0 1 0] /BS << /W 2 /S /D /D [3 2] >>");
    let cache = RenderCache::new();
    let full = border_bitmap(&pdf, &cache);
    let pixels = rasterize_pixels_with_settings(&pdf, &cache, 0, 400, &border_settings()).unwrap();
    assert_eq!(bytemuck::cast_slice::<_, u8>(&pixels.pixels), full.rgba);
    for rotation in 0..4 {
        let key = RenderKey {
            page: 0,
            width: 400,
            rotation,
            night: false,
            tile: None,
        };
        let full = crate::bitmap::rotate(border_bitmap(&pdf, &cache), rotation);
        let tile = Tile {
            scale_bits: 2.0_f32.to_bits(),
            x: 17,
            y: 23,
            size: [240, 210],
        };
        let cropped =
            rasterize_tile_with_settings(&pdf, &cache, key, tile, &border_settings()).unwrap();
        for y in 0..210 {
            for x in 0..240 {
                assert_eq!(
                    cropped.pixels[y * 240 + x].to_array(),
                    full.rgba[((y + 23) * full.size[0] + x + 17) * 4..][..4],
                    "rotation {rotation}, {x},{y}"
                );
            }
        }
    }
    // A nontrivial crop transform still places borders in page coordinates.
    let image = render_pixels(
        &pdf.pages()[0],
        &cache,
        [200, 150],
        hayro::kurbo::Affine::translate((-40.0, -50.0))
            * hayro::kurbo::Affine::new([1.0, 0.0, 0.0, -1.0, 0.0, 150.0]),
        &border_settings(),
    )
    .unwrap();
    assert!(image.pixels.iter().any(|p| p.g() == 255 && p.r() == 0));
}

#[test]
fn hidden_annotation_slots_omit_embedded_appearances_and_restore_them() {
    let pdf = fixture("/C [1 0 0] /AP << /N 4 0 R >>");
    let cache = RenderCache::new();
    let mut settings = RenderSettings::default();
    let visible = rasterize_pixels_with_settings(&pdf, &cache, 0, 400, &settings).unwrap();
    assert_eq!(pixel(&visible, 80, 170), [0, 0, 255]);
    settings.hidden_annotations = vec![0].into();
    let hidden = rasterize_pixels_with_settings(&pdf, &cache, 0, 400, &settings).unwrap();
    assert_eq!(pixel(&hidden, 80, 170), [255; 3]);
    settings.hidden_annotations = Default::default();
    let restored = rasterize_pixels_with_settings(&pdf, &cache, 0, 400, &settings).unwrap();
    assert_eq!(restored.pixels, visible.pixels);
}
