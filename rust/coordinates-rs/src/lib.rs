//! Zero-allocation coordinate translation and screen geometry for Yuna.

#![forbid(unsafe_code)]

use pyo3::prelude::*;

/// Convert coordinate to physical pixel values, clamped within bounds.
#[inline]
pub fn to_pixels_core(
    x: f64,
    y: f64,
    bounds_x: i32,
    bounds_y: i32,
    bounds_w: i32,
    bounds_h: i32,
    normalized_max: i32,
    normalized: Option<bool>,
) -> (i32, i32) {
    let n_max = normalized_max as f64;
    let is_norm = match normalized {
        Some(explicit) => explicit,
        None => {
            if x > n_max || y > n_max {
                false
            } else if x >= 0.0 && x <= n_max && y >= 0.0 && y <= n_max {
                true
            } else {
                false
            }
        }
    };

    let (px, py) = if is_norm {
        let px = bounds_x as f64 + ((x / n_max) * bounds_w as f64).round();
        let py = bounds_y as f64 + ((y / n_max) * bounds_h as f64).round();
        (px as i32, py as i32)
    } else {
        (x.round() as i32, y.round() as i32)
    };

    let right = bounds_x + bounds_w;
    let bottom = bounds_y + bounds_h;

    let clamped_x = bounds_x.max(px.min(right - 1));
    let clamped_y = bounds_y.max(py.min(bottom - 1));

    (clamped_x, clamped_y)
}

/// Convert physical pixel coordinates to normalized space [0, normalized_max].
#[inline]
pub fn to_normalized_core(
    x_pixel: f64,
    y_pixel: f64,
    bounds_x: i32,
    bounds_y: i32,
    bounds_w: i32,
    bounds_h: i32,
    normalized_max: i32,
) -> (i32, i32) {
    if bounds_w <= 0 || bounds_h <= 0 {
        return (0, 0);
    }

    let rel_x = x_pixel - bounds_x as f64;
    let rel_y = y_pixel - bounds_y as f64;

    let n_max = normalized_max as f64;
    let norm_x = ((rel_x / bounds_w as f64) * n_max).round() as i32;
    let norm_y = ((rel_y / bounds_h as f64) * n_max).round() as i32;

    (norm_x.clamp(0, normalized_max), norm_y.clamp(0, normalized_max))
}

#[pyfunction]
#[pyo3(name = "to_pixels", signature = (x, y, bounds_x, bounds_y, bounds_w, bounds_h, normalized_max=1000, normalized=None))]
pub fn py_to_pixels(
    x: f64,
    y: f64,
    bounds_x: i32,
    bounds_y: i32,
    bounds_w: i32,
    bounds_h: i32,
    normalized_max: i32,
    normalized: Option<bool>,
) -> (i32, i32) {
    to_pixels_core(
        x,
        y,
        bounds_x,
        bounds_y,
        bounds_w,
        bounds_h,
        normalized_max,
        normalized,
    )
}

#[pyfunction]
#[pyo3(name = "to_normalized", signature = (x_pixel, y_pixel, bounds_x, bounds_y, bounds_w, bounds_h, normalized_max=1000))]
pub fn py_to_normalized(
    x_pixel: f64,
    y_pixel: f64,
    bounds_x: i32,
    bounds_y: i32,
    bounds_w: i32,
    bounds_h: i32,
    normalized_max: i32,
) -> (i32, i32) {
    to_normalized_core(
        x_pixel,
        y_pixel,
        bounds_x,
        bounds_y,
        bounds_w,
        bounds_h,
        normalized_max,
    )
}

#[pyfunction]
#[pyo3(name = "normalize_bounds", signature = (left, top, right, bottom, bounds_x, bounds_y, bounds_w, bounds_h, normalized_max=1000))]
pub fn py_normalize_bounds(
    left: f64,
    top: f64,
    right: f64,
    bottom: f64,
    bounds_x: i32,
    bounds_y: i32,
    bounds_w: i32,
    bounds_h: i32,
    normalized_max: i32,
) -> (i32, i32, i32, i32) {
    let (nl, nt) = to_normalized_core(
        left,
        top,
        bounds_x,
        bounds_y,
        bounds_w,
        bounds_h,
        normalized_max,
    );
    let (nr, nb) = to_normalized_core(
        right,
        bottom,
        bounds_x,
        bounds_y,
        bounds_w,
        bounds_h,
        normalized_max,
    );
    (nl, nt, nr, nb)
}

#[pymodule]
#[pyo3(name = "_native")]
fn native_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(py_to_pixels, m)?)?;
    m.add_function(wrap_pyfunction!(py_to_normalized, m)?)?;
    m.add_function(wrap_pyfunction!(py_normalize_bounds, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_to_pixels_center() {
        let (px, py) = to_pixels_core(500.0, 500.0, 0, 0, 1920, 1080, 1000, None);
        assert_eq!((px, py), (960, 540));
    }

    #[test]
    fn test_to_pixels_origin() {
        let (px, py) = to_pixels_core(0.0, 0.0, 0, 0, 1920, 1080, 1000, None);
        assert_eq!((px, py), (0, 0));
    }

    #[test]
    fn test_to_pixels_clamping() {
        let (px, py) = to_pixels_core(1000.0, 1000.0, 0, 0, 1920, 1080, 1000, None);
        assert_eq!((px, py), (1919, 1079));
    }

    #[test]
    fn test_to_pixels_raw() {
        let (px, py) = to_pixels_core(1200.0, 800.0, 0, 0, 1920, 1080, 1000, None);
        assert_eq!((px, py), (1200, 800));
    }

    #[test]
    fn test_to_normalized() {
        let (nx, ny) = to_normalized_core(960.0, 540.0, 0, 0, 1920, 1080, 1000);
        assert_eq!((nx, ny), (500, 500));
    }
}
