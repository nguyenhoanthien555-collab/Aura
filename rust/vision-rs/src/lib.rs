//! High-performance Computer Vision and UI Affordance Perception engine for Yuna.

#![forbid(unsafe_code)]

use pyo3::prelude::*;

/// 64-bit Perceptual Hash (pHash) from raw 8x8 grayscale pixel buffer.
#[pyfunction]
pub fn compute_phash(pixels: &[u8]) -> String {
    if pixels.is_empty() {
        return "0000000000000000".to_string();
    }
    let sum: u64 = pixels.iter().map(|&p| p as u64).sum();
    let avg = (sum as f64) / (pixels.len() as f64);
    let mut hash: u64 = 0;
    for (i, &p) in pixels.iter().take(64).enumerate() {
        if (p as f64) > avg {
            hash |= 1u64 << (63 - i);
        }
    }
    format!("{:016x}", hash)
}

/// Bitwise Hamming distance between two 16-hex perceptual hashes using POPCNT.
#[pyfunction]
pub fn hamming_distance(hash1: &str, hash2: &str) -> u32 {
    let val1 = match u64::from_str_radix(hash1.trim(), 16) {
        Ok(v) => v,
        Err(_) => return 64,
    };
    let val2 = match u64::from_str_radix(hash2.trim(), 16) {
        Ok(v) => v,
        Err(_) => return 64,
    };
    (val1 ^ val2).count_ones()
}

/// Calculate Intersection over Union (IoU) between two bounding boxes [left, top, right, bottom].
#[pyfunction]
pub fn calculate_iou(box_a: (i32, i32, i32, i32), box_b: (i32, i32, i32, i32)) -> f64 {
    let (la, ta, ra, ba) = box_a;
    let (lb, tb, rb, bb) = box_b;

    let ix1 = la.max(lb);
    let iy1 = ta.max(tb);
    let ix2 = ra.min(rb);
    let iy2 = ba.min(bb);

    let inter_w = 0.max(ix2 - ix1);
    let inter_h = 0.max(iy2 - iy1);
    let inter_area = (inter_w as i64) * (inter_h as i64);

    if inter_area <= 0 {
        return 0.0;
    }

    let area_a = 1.max(((ra - la) as i64) * ((ba - ta) as i64));
    let area_b = 1.max(((rb - lb) as i64) * ((bb - tb) as i64));
    let union_area = area_a + area_b - inter_area;

    (inter_area as f64) / (1.max(union_area) as f64)
}

/// Non-Maximum Suppression (NMS) over bounding boxes [xmin, ymin, xmax, ymax].
#[pyfunction]
#[pyo3(signature = (boxes, iou_threshold = 0.40))]
pub fn nms_boxes(
    mut boxes: Vec<(i32, i32, i32, i32)>,
    iou_threshold: f64,
) -> Vec<(i32, i32, i32, i32)> {
    if boxes.is_empty() {
        return Vec::new();
    }
    // Sort by area descending
    boxes.sort_by_key(|b| -((b.2 - b.0) * (b.3 - b.1)));
    let mut kept: Vec<(i32, i32, i32, i32)> = Vec::new();

    for b in boxes {
        let b_area = ((b.2 - b.0) * (b.3 - b.1)) as f64;
        let mut overlap = false;
        for &k in &kept {
            let ixmin = b.0.max(k.0);
            let iymin = b.1.max(k.1);
            let ixmax = b.2.min(k.2);
            let iymax = b.3.min(k.3);

            if ixmax > ixmin && iymax > iymin {
                let iarea = ((ixmax - ixmin) * (iymax - iymin)) as f64;
                let k_area = ((k.2 - k.0) * (k.3 - k.1)) as f64;
                let iou = iarea / (b_area + k_area - iarea);
                if iou > iou_threshold {
                    overlap = true;
                    break;
                }
            }
        }
        if !overlap {
            kept.push(b);
        }
    }
    kept
}

/// High-throughput Sobel edge gradient and flood-fill connected component detector.
/// Replaces ~300,000 pure Python loop iterations with sub-millisecond native Rust.
#[pyfunction]
#[pyo3(signature = (pixels, sw, sh, min_area_ratio = 0.0005, max_area_ratio = 0.70, iou_threshold = 0.40))]
pub fn extract_affordance_boxes(
    pixels: &[u8],
    sw: usize,
    sh: usize,
    min_area_ratio: f64,
    max_area_ratio: f64,
    iou_threshold: f64,
) -> Vec<(i32, i32, i32, i32)> {
    let total_pixels = sw * sh;
    if pixels.len() < total_pixels || sw < 4 || sh < 4 {
        return Vec::new();
    }

    // 1. Edge gradient thresholding (Sobel approximation)
    let mut gradient_map = vec![0u8; total_pixels];
    for y in 1..sh - 1 {
        let row_curr = y * sw;
        let row_prev = (y - 1) * sw;
        let row_next = (y + 1) * sw;
        for x in 1..sw - 1 {
            let gx = (pixels[row_curr + x + 1] as i32 - pixels[row_curr + x - 1] as i32).abs();
            let gy = (pixels[row_next + x] as i32 - pixels[row_prev + x] as i32).abs();
            let grad = (gx + gy).min(255);
            if grad > 35 {
                gradient_map[row_curr + x] = 255;
            }
        }
    }

    // 2. Connected Component Bounding Box Detection
    let mut visited = vec![0u8; total_pixels];
    let mut rectangles: Vec<(i32, i32, i32, i32)> = Vec::new();

    for y in (2..sh.saturating_sub(2)).step_by(3) {
        for x in (2..sw.saturating_sub(2)).step_by(3) {
            let idx = y * sw + x;
            if gradient_map[idx] == 255 && visited[idx] == 0 {
                let mut min_x = x;
                let mut max_x = x;
                let mut min_y = y;
                let mut max_y = y;
                let mut q = vec![(x, y)];
                visited[idx] = 1;
                let mut pixel_count = 0;

                while let Some((cx, cy)) = q.pop() {
                    pixel_count += 1;
                    if pixel_count >= 1200 {
                        break;
                    }
                    if cx < min_x { min_x = cx; }
                    if cx > max_x { max_x = cx; }
                    if cy < min_y { min_y = cy; }
                    if cy > max_y { max_y = cy; }

                    let neighbors = [
                        (cx.wrapping_add(2), cy),
                        (cx.wrapping_sub(2), cy),
                        (cx, cy.wrapping_add(2)),
                        (cx, cy.wrapping_sub(2)),
                    ];
                    for (nx, ny) in neighbors {
                        if nx < sw && ny < sh {
                            let nidx = ny * sw + nx;
                            if gradient_map[nidx] == 255 && visited[nidx] == 0 {
                                visited[nidx] = 1;
                                q.push((nx, ny));
                            }
                        }
                    }
                }

                let w = (max_x - min_x + 1) as i32;
                let h = (max_y - min_y + 1) as i32;
                let area_ratio = (w as f64 * h as f64) / (total_pixels as f64);
                if area_ratio >= min_area_ratio && area_ratio <= max_area_ratio && w >= 8 && h >= 8 {
                    rectangles.push((min_x as i32, min_y as i32, max_x as i32, max_y as i32));
                }
            }
        }
    }

    // 3. NMS Deduplication
    nms_boxes(rectangles, iou_threshold)
}

/// Dynamic radius scaling per Argon Recommendation 2:
/// R = max(60, min(120, int(element_width * 0.75)))
#[pyfunction]
#[pyo3(signature = (element_width = None, default_radius = 80))]
pub fn calculate_adaptive_radius(element_width: Option<i32>, default_radius: i32) -> i32 {
    if let Some(w) = element_width {
        if w > 0 {
            let scaled = (w as f64 * 0.75) as i32;
            return 60.max(120.min(scaled));
        }
    }
    default_radius
}

/// Compute composite visual drift score and euclidean distance.
#[pyfunction]
#[pyo3(signature = (abs_cx, abs_cy, phys_x, phys_y, radius, cand_w, cand_h, phys_exp_w, phys_exp_h, cand_aspect, exp_aspect, hamming_dist = None))]
pub fn compute_drift_score(
    abs_cx: i32,
    abs_cy: i32,
    phys_x: i32,
    phys_y: i32,
    radius: i32,
    cand_w: i32,
    cand_h: i32,
    phys_exp_w: i32,
    phys_exp_h: i32,
    cand_aspect: f64,
    exp_aspect: f64,
    hamming_dist: Option<u32>,
) -> (f64, f64) {
    let dx = (abs_cx - phys_x) as f64;
    let dy = (abs_cy - phys_y) as f64;
    let dist = (dx * dx + dy * dy).sqrt();

    let rad = 1.0f64.max(radius as f64);
    let proximity_score = 0.0f64.max(1.0 - (dist / rad));

    let max_w = 1.0f64.max((cand_w.max(phys_exp_w)) as f64);
    let max_h = 1.0f64.max((cand_h.max(phys_exp_h)) as f64);
    let w_diff = ((cand_w - phys_exp_w).abs() as f64) / max_w;
    let h_diff = ((cand_h - phys_exp_h).abs() as f64) / max_h;
    let size_score = 0.0f64.max(1.0 - 0.5 * (w_diff + h_diff));

    let exp_asp = 1.0f64.max(exp_aspect);
    let aspect_diff = (cand_aspect - exp_aspect).abs() / exp_asp;
    let aspect_score = 0.0f64.max(1.0 - aspect_diff);

    let score = if let Some(hamm) = hamming_dist {
        let phash_score = 0.0f64.max(1.0 - ((hamm as f64) / 64.0));
        0.30 * proximity_score + 0.30 * phash_score + 0.20 * size_score + 0.20 * aspect_score
    } else {
        0.40 * proximity_score + 0.30 * size_score + 0.30 * aspect_score
    };

    (score, dist)
}

/// Compute Argon multi-factor affordance scoring:
/// score = w_dist * (1.0 - norm_dist) + w_role * role_match + w_contrast * norm_contrast
#[pyfunction]
#[pyo3(signature = (cx, cy, target_x, target_y, search_radius_px, role_match, contrast_ratio))]
pub fn compute_argon_affordance_score(
    cx: i32,
    cy: i32,
    target_x: i32,
    target_y: i32,
    search_radius_px: f64,
    role_match: f64,
    contrast_ratio: f64,
) -> (f64, f64) {
    let dx = (cx - target_x) as f64;
    let dy = (cy - target_y) as f64;
    let dist = (dx * dx + dy * dy).sqrt();

    if dist > search_radius_px {
        return (-1.0, dist);
    }

    let norm_dist = 0.0f64.max(1.0 - (dist / search_radius_px));
    let norm_contrast = 1.0f64.min(0.0f64.max((contrast_ratio - 1.0) / 3.0));

    let composite_score = (0.50 * norm_dist) + (0.30 * role_match) + (0.20 * norm_contrast);
    (composite_score, dist)
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(compute_phash, m)?)?;
    m.add_function(wrap_pyfunction!(hamming_distance, m)?)?;
    m.add_function(wrap_pyfunction!(calculate_iou, m)?)?;
    m.add_function(wrap_pyfunction!(nms_boxes, m)?)?;
    m.add_function(wrap_pyfunction!(extract_affordance_boxes, m)?)?;
    m.add_function(wrap_pyfunction!(calculate_adaptive_radius, m)?)?;
    m.add_function(wrap_pyfunction!(compute_drift_score, m)?)?;
    m.add_function(wrap_pyfunction!(compute_argon_affordance_score, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_hamming_distance() {
        assert_eq!(hamming_distance("0000000000000000", "0000000000000000"), 0);
        assert_eq!(hamming_distance("ffffffffffffffff", "0000000000000000"), 64);
        assert_eq!(hamming_distance("f0f0f0f0f0f0f0f0", "0f0f0f0f0f0f0f0f"), 64);
        assert_eq!(hamming_distance("invalid", "0000000000000000"), 64);
    }

    #[test]
    fn test_compute_phash() {
        let mut pixels = vec![0u8; 64];
        pixels[0] = 255;
        let h = compute_phash(&pixels);
        assert_eq!(h, "8000000000000000");

        let all_ones = vec![255u8; 64];
        // If all pixels are equal, none are > avg, so all bits 0
        assert_eq!(compute_phash(&all_ones), "0000000000000000");
    }

    #[test]
    fn test_calculate_iou() {
        let box1 = (0, 0, 10, 10);
        let box2 = (0, 0, 10, 10);
        assert!((calculate_iou(box1, box2) - 1.0).abs() < 1e-6);

        let box3 = (10, 10, 20, 20);
        assert_eq!(calculate_iou(box1, box3), 0.0);
    }

    #[test]
    fn test_nms_boxes() {
        let boxes = vec![
            (10, 10, 100, 100),
            (12, 12, 98, 98),
            (200, 200, 300, 300),
        ];
        let kept = nms_boxes(boxes, 0.5);
        assert_eq!(kept.len(), 2);
    }

    #[test]
    fn test_adaptive_radius_and_scoring() {
        assert_eq!(calculate_adaptive_radius(Some(100), 80), 75);
        assert_eq!(calculate_adaptive_radius(Some(200), 80), 120);
        assert_eq!(calculate_adaptive_radius(Some(40), 80), 60);
        assert_eq!(calculate_adaptive_radius(None, 80), 80);

        let (score, dist) = compute_drift_score(50, 50, 50, 50, 80, 60, 40, 60, 40, 1.5, 1.5, None);
        assert!((score - 1.0).abs() < 1e-4);
        assert_eq!(dist, 0.0);

        let (aff_score, aff_dist) = compute_argon_affordance_score(100, 100, 100, 100, 160.0, 1.0, 4.0);
        assert!((aff_score - 1.0).abs() < 1e-4);
        assert_eq!(aff_dist, 0.0);
    }
}
