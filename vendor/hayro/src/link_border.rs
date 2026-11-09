//! Fallback appearance for Link annotations without an appearance stream.
use crate::Renderer;
use hayro_interpret::hayro_syntax::{
    object::{Array, Dict, MaybeRef, Name, Object, Rect as PdfRect},
    page::Page,
};
use hayro_interpret::{
    BlendMode, DrawProps, Paint, StrokeProps,
    color::{AlphaColor, Color},
};
use kurbo::{Affine, BezPath, Rect, Shape};

impl Renderer<'_> {
    pub(crate) fn draw_link_borders(&mut self, page: &Page<'_>, transform: Affine) {
        for annotation in annotations(page) {
            // The interpreter already owns explicit appearances. AP takes
            // precedence even if its normal appearance cannot be resolved.
            if annotation.get::<Dict<'_>>(b"AP").is_some() {
                continue;
            }
            let Some(bounds) = annotation.get::<PdfRect>(b"Rect") else {
                continue;
            };
            let rect = Rect::from_points((bounds.x0, bounds.y0), (bounds.x1, bounds.y1));
            if !rect.is_finite() || rect.width() <= 0.0 || rect.height() <= 0.0 {
                continue;
            }
            let mut stroke = StrokeProps::default();
            let mut underline = false;
            let mut radius = 0.0;
            if let Some(style) = annotation.get::<Dict<'_>>(b"BS") {
                stroke.line_width = style.get::<f32>(b"W").unwrap_or(1.0);
                match style.get::<Name<'_>>(b"S").as_ref().map(AsRef::as_ref) {
                    Some(b"U") => underline = true,
                    Some(b"D") => {
                        if let Some(dashes) = style.get::<Array<'_>>(b"D") {
                            stroke.dash_array = dashes.iter::<f32>().take(32).collect();
                        } else {
                            stroke.dash_array.push(3.0);
                        }
                    }
                    _ => {}
                }
            } else if let Some(border) = annotation.get::<Array<'_>>(b"Border") {
                let mut items = border.flex_iter();
                let horizontal = items.next::<f32>().unwrap_or(0.0);
                let vertical = items.next::<f32>().unwrap_or(0.0);
                radius = horizontal.min(vertical).max(0.0);
                stroke.line_width = items.next::<f32>().unwrap_or(1.0);
                if let Some(dashes) = items.next::<Array<'_>>() {
                    stroke.dash_array = dashes.iter::<f32>().take(32).collect();
                }
            }
            if !stroke.line_width.is_finite() || stroke.line_width <= 0.0 {
                continue;
            }
            let Some(color) = color(&annotation) else {
                continue;
            };
            if stroke.dash_array.iter().any(|n| !n.is_finite() || *n < 0.0)
                || (!stroke.dash_array.is_empty() && stroke.dash_array.iter().all(|n| *n == 0.0))
            {
                stroke.dash_array.clear();
            }
            let path = if underline {
                // PDF user space has its origin at the bottom of the page.
                let mut path = BezPath::new();
                path.move_to((rect.x0, rect.y0));
                path.line_to((rect.x1, rect.y0));
                path
            } else {
                rect.to_rounded_rect(f64::from(radius)).to_path(0.1)
            };
            self.stroke_path(
                &path,
                DrawProps {
                    transform,
                    paint: Paint::Color(color),
                    soft_mask: None,
                    blend_mode: BlendMode::Normal,
                },
                &stroke,
                false,
            );
        }
    }
}

pub(super) fn annotations<'a>(page: &Page<'a>) -> impl Iterator<Item = Dict<'a>> + 'a {
    let xref = page.xref();
    page.raw()
        .get::<Array<'a>>(b"Annots")
        .into_iter()
        .flat_map(|array| array.raw_iter().take(100_000))
        .filter_map(move |entry| match entry {
            MaybeRef::Ref(reference) => xref.get::<Dict<'_>>(reference.into()),
            MaybeRef::NotRef(Object::Dict(dict)) => Some(dict),
            _ => None,
        })
        .filter(|annotation| {
            annotation
                .get::<Name<'_>>(b"Subtype")
                .as_ref()
                .map(AsRef::as_ref)
                == Some(b"Link".as_slice())
                && annotation.get::<u32>(b"F").unwrap_or(0) & (2 | 32) == 0
        })
}

pub(super) fn color(annotation: &Dict<'_>) -> Option<Color> {
    let Some(array) = annotation.get::<Array<'_>>(b"C") else {
        return Some(Color::from_rgba(AlphaColor::from_rgb8(0, 0, 0)));
    };
    let values: Vec<_> = array
        .iter::<f32>()
        .take(5)
        .map(|n| n.clamp(0.0, 1.0))
        .collect();
    let rgb = match values.as_slice() {
        [] => return None,
        [gray] => [*gray; 3],
        [r, g, b] => [*r, *g, *b],
        [c, m, y, k] => [
            1.0 - (c + k).min(1.0),
            1.0 - (m + k).min(1.0),
            1.0 - (y + k).min(1.0),
        ],
        _ => return None,
    };
    Some(Color::from_rgba(AlphaColor::from_rgb8(
        (rgb[0] * 255.0).round() as u8,
        (rgb[1] * 255.0).round() as u8,
        (rgb[2] * 255.0).round() as u8,
    )))
}
