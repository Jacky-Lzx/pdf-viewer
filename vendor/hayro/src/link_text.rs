//! Link regions in output coordinates. Child renderers (masks and patterns)
//! start without regions so their drawing never changes a page's opacity.
use hayro_interpret::{
    color::{AlphaColor, Color},
    hayro_syntax::{
        object::{Array, Rect as PdfRect},
        page::Page,
    },
};
use kurbo::{Affine, Point, Rect};

struct Region {
    rect: Rect,
    color: [f32; 4],
    // Prefix maximum makes point queries stop before earlier nonoverlapping rows.
    max_y: f64,
}

#[derive(Default)]
pub(super) struct LinkText {
    regions: Vec<Region>,
}

impl LinkText {
    pub(super) fn new(page: &Page<'_>, transform: Affine) -> Self {
        let mut regions = Vec::new();
        for annotation in super::link_border::annotations(page) {
            if regions.len() >= 100_000 {
                break;
            }
            let Some(bounds) = annotation.get::<PdfRect>(b"Rect") else {
                continue;
            };
            let bounds = Rect::from_points((bounds.x0, bounds.y0), (bounds.x1, bounds.y1));
            if !bounds.is_finite() || bounds.width() <= 0.0 || bounds.height() <= 0.0 {
                continue;
            }
            // Borderless and transparent-border links still have linked text.
            let color = annotation
                .get::<Array<'_>>(b"C")
                .and_then(|_| super::link_border::color(&annotation))
                .unwrap_or_else(|| Color::from_rgba(AlphaColor::from_rgb8(26, 64, 204)))
                .to_rgba()
                .components();
            let before = regions.len();
            if let Some(quads) = annotation.get::<Array<'_>>(b"QuadPoints") {
                let mut numbers = quads.iter::<f64>().take(8192);
                while let Some(x) = numbers.next() {
                    if regions.len() >= 100_000 {
                        break;
                    }
                    let mut points = [0.0; 8];
                    points[0] = x;
                    if !points[1..]
                        .iter_mut()
                        .all(|slot| numbers.next().map(|n| *slot = n).is_some())
                    {
                        break;
                    }
                    let rect = points
                        .as_chunks::<2>()
                        .0
                        .iter()
                        .map(|p| Point::new(p[0], p[1]))
                        .fold(
                            Rect::new(
                                f64::INFINITY,
                                f64::INFINITY,
                                f64::NEG_INFINITY,
                                f64::NEG_INFINITY,
                            ),
                            |r, p| {
                                Rect::new(
                                    r.x0.min(p.x),
                                    r.y0.min(p.y),
                                    r.x1.max(p.x),
                                    r.y1.max(p.y),
                                )
                            },
                        )
                        .intersect(bounds);
                    if rect.is_finite() && rect.width() > 0.0 && rect.height() > 0.0 {
                        Self::push(&mut regions, transform.transform_rect_bbox(rect), color);
                    }
                }
            }
            if regions.len() == before {
                Self::push(&mut regions, transform.transform_rect_bbox(bounds), color);
            }
        }
        regions.sort_by(|a, b| a.rect.y0.total_cmp(&b.rect.y0));
        let mut max_y = f64::NEG_INFINITY;
        for region in &mut regions {
            max_y = max_y.max(region.rect.y1);
            region.max_y = max_y;
        }
        Self { regions }
    }

    fn push(regions: &mut Vec<Region>, rect: Rect, color: [f32; 4]) {
        if rect.is_finite() && rect.width() > 0.0 && rect.height() > 0.0 {
            regions.push(Region {
                rect,
                color,
                max_y: rect.y1,
            });
        }
    }

    pub(super) fn is_empty(&self) -> bool {
        self.regions.is_empty()
    }

    pub(super) fn color(&self, point: Point, opacity: f32) -> Option<Color> {
        let end = self
            .regions
            .partition_point(|region| region.rect.y0 <= point.y);
        for region in self.regions[..end].iter().rev() {
            if region.max_y < point.y {
                break;
            }
            if region.rect.contains(point) {
                let mut color = region.color;
                color[3] = opacity;
                return Some(Color::from_rgba(AlphaColor::new(color)));
            }
        }
        None
    }
}
