use serde::{Deserialize, Serialize};

use crate::game_engine::osu_state::OsuScene;

pub const VISUAL_SAMPLE_W: usize = 160;
pub const VISUAL_SAMPLE_H: usize = 90;

/// Compact downsampled (`160x90`) luminance and ROI feature signature extracted from the
/// DWM-composited `osu!lazer` client viewport for pure-Rust visual fallback sync.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct VisualFrameSignature {
    pub width: u32,
    pub height: u32,
    pub center_luma: f32,
    pub top_bar_luma: f32,
    pub top_left_bar_luma: f32,
    pub top_right_hud_ratio: f32,
    pub right_carousel_edge_energy: f32,
    pub red_overlay_ratio: f32,
    pub guest_overlay_pink_ratio: f32,
    pub song_select_footer_chroma_ratio: f32,
    pub center_pink_logo_ratio: f32,
    pub mean_frame_delta: f32,
}

/// Computes ROI features from a top-down `VISUAL_SAMPLE_W x VISUAL_SAMPLE_H` BGRA pixel buffer.
pub fn compute_visual_signature_from_bgra(
    bgra: &[u8],
    prev_luma: Option<&[u8]>,
) -> Option<(VisualFrameSignature, Vec<u8>)> {
    let pixel_count = VISUAL_SAMPLE_W * VISUAL_SAMPLE_H;
    if bgra.len() < pixel_count * 4 {
        return None;
    }

    let mut luma = vec![0u8; pixel_count];
    let mut center_sum = 0.0f64;
    let mut center_n = 0usize;
    let mut top_bar_sum = 0.0f64;
    let mut top_bar_n = 0usize;
    let mut tl_sum = 0.0f64;
    let mut tl_n = 0usize;
    let mut tr_bright = 0usize;
    let mut tr_n = 0usize;
    let mut red_hits = 0usize;
    let mut center_pink_hits = 0usize;
    let mut guest_pink_hits = 0usize;
    let mut guest_n = 0usize;
    let mut footer_chroma_hits = 0usize;
    let mut footer_n = 0usize;
    let mut delta_sum = 0.0f64;

    for y in 0..VISUAL_SAMPLE_H {
        for x in 0..VISUAL_SAMPLE_W {
            let idx = y * VISUAL_SAMPLE_W + x;
            let off = idx * 4;
            let b = f32::from(bgra[off]);
            let g = f32::from(bgra[off + 1]);
            let r = f32::from(bgra[off + 2]);
            let y_val = (0.299 * r + 0.587 * g + 0.114 * b).clamp(0.0, 255.0);
            let y_u8 = y_val.round() as u8;
            luma[idx] = y_u8;

            if let Some(prev) = prev_luma
                && prev.len() == pixel_count
            {
                delta_sum += (f64::from(y_u8) - f64::from(prev[idx])).abs();
            }

            // Full osu!lazer top toolbar strip: y in 0..5 (hidden during active gameplay).
            if y < 5 {
                top_bar_sum += f64::from(y_val);
                top_bar_n += 1;
                // Top-right Guest pill turns bright magenta/pink when ACCOUNT LoginOverlay is open.
                if (110..138).contains(&x) {
                    guest_n += 1;
                    if r > 150.0 && r > g * 1.4 && b > 60.0 {
                        guest_pink_hits += 1;
                    }
                }
            }

            // Center playfield ROI: x in 20%..80%, y in 15%..85%
            if (32..128).contains(&x) && (14..76).contains(&y) {
                center_sum += f64::from(y_val);
                center_n += 1;
                if r > 125.0 && r > g * 1.45 && r > b * 1.45 {
                    red_hits += 1;
                }
                if r > 130.0 && r > g * 1.35 && b > 65.0 {
                    center_pink_hits += 1;
                }
            }

            // Top-left HP bar strip: x in 2%..40%, y in 1%..7%
            if (3..64).contains(&x) && (1..7).contains(&y) {
                tl_sum += f64::from(y_val);
                tl_n += 1;
            }

            // Top-right HUD (score/acc/progress ring): x in 72%..98%, y in 2%..16%
            if (115..157).contains(&x) && (2..15).contains(&y) {
                tr_n += 1;
                if y_val > 165.0 {
                    tr_bright += 1;
                }
            }

            // Song Select bottom-left hot-pink `< Back` button: x in 2..30, y in 83..90.
            // Empirically 0.70 in SongSelect vs 0.00 in Main Menu / LoginOverlay / Playing.
            if y >= 83 && (2..30).contains(&x) {
                footer_n += 1;
                if r > 165.0 && r > g * 1.75 && b > 85.0 && r > b * 1.10 {
                    footer_chroma_hits += 1;
                }
            }
        }
    }

    // Right-half vertical edge energy (beatmap carousel cards in osu!lazer SongSelect)
    let mut edge_sum = 0.0f64;
    let mut edge_n = 0usize;
    for y in 16..74 {
        for x in 86..154 {
            let cur = f64::from(luma[y * VISUAL_SAMPLE_W + x]);
            let up = f64::from(luma[(y - 1) * VISUAL_SAMPLE_W + x]);
            edge_sum += (cur - up).abs();
            edge_n += 1;
        }
    }

    let sig = VisualFrameSignature {
        width: VISUAL_SAMPLE_W as u32,
        height: VISUAL_SAMPLE_H as u32,
        center_luma: if center_n > 0 {
            (center_sum / center_n as f64) as f32
        } else {
            0.0
        },
        top_bar_luma: if top_bar_n > 0 {
            (top_bar_sum / top_bar_n as f64) as f32
        } else {
            0.0
        },
        top_left_bar_luma: if tl_n > 0 {
            (tl_sum / tl_n as f64) as f32
        } else {
            0.0
        },
        top_right_hud_ratio: if tr_n > 0 {
            tr_bright as f32 / tr_n as f32
        } else {
            0.0
        },
        right_carousel_edge_energy: if edge_n > 0 {
            (edge_sum / edge_n as f64) as f32
        } else {
            0.0
        },
        red_overlay_ratio: if center_n > 0 {
            red_hits as f32 / center_n as f32
        } else {
            0.0
        },
        guest_overlay_pink_ratio: if guest_n > 0 {
            guest_pink_hits as f32 / guest_n as f32
        } else {
            0.0
        },
        song_select_footer_chroma_ratio: if footer_n > 0 {
            footer_chroma_hits as f32 / footer_n as f32
        } else {
            0.0
        },
        center_pink_logo_ratio: if center_n > 0 {
            center_pink_hits as f32 / center_n as f32
        } else {
            0.0
        },
        mean_frame_delta: if prev_luma.is_some_and(|p| p.len() == pixel_count) {
            (delta_sum / pixel_count as f64) as f32
        } else {
            0.0
        },
    };

    Some((sig, luma))
}

/// Pure-Rust heuristic scene classifier calibrated empirically against real `osu!lazer` frames
/// when `tosu` WebSocket is offline.
pub fn classify_visual_scene(sig: &VisualFrameSignature, prev_scene: OsuScene) -> OsuScene {
    // 1. Fail overlay (dim red screen, no Song Select footer).
    if sig.red_overlay_ratio > 0.22
        && sig.center_luma < 105.0
        && sig.song_select_footer_chroma_ratio < 0.08
    {
        return OsuScene::Fail;
    }
    // 2. Song Select: unmistakable bottom-left hot-pink `< Back` button (`~0.70` vs `0.00` elsewhere),
    //    or strong right-side beatmap carousel without LoginOverlay / Main Menu logo.
    if sig.song_select_footer_chroma_ratio >= 0.25 {
        return OsuScene::SongSelect;
    }
    if sig.right_carousel_edge_energy >= 14.0
        && sig.center_luma >= 42.0
        && sig.guest_overlay_pink_ratio < 0.08
        && sig.center_pink_logo_ratio < 0.045
    {
        return OsuScene::SongSelect;
    }
    // 3. Main Menu / ACCOUNT LoginOverlay / Splash — NEVER misclassify as Playing!
    if sig.guest_overlay_pink_ratio >= 0.08
        || sig.center_pink_logo_ratio >= 0.045
        || sig.top_bar_luma >= 28.0
    {
        if prev_scene == OsuScene::Playing && sig.center_luma > 72.0 {
            return OsuScene::Results;
        }
        return OsuScene::Menu;
    }
    // 4. Active Gameplay (`Playing`): top toolbar is gone (`top_bar_luma < 28`), no Song Select
    //    footer, dimmed playfield (`center_luma < 52`), and active gameplay HUD/HP presence.
    if sig.center_luma < 52.0
        && sig.right_carousel_edge_energy < 13.0
        && (sig.top_left_bar_luma > 34.0
            || sig.top_right_hud_ratio > 0.015
            || (sig.top_bar_luma >= 5.0 && sig.top_bar_luma < 28.0 && sig.center_luma < 38.0))
    {
        return OsuScene::Playing;
    }
    if prev_scene == OsuScene::Playing && sig.center_luma > 72.0 {
        return OsuScene::Results;
    }
    if prev_scene == OsuScene::Unknown {
        OsuScene::Menu
    } else {
        prev_scene
    }
}

/// Detects the real `SongSelect -> Playing` transition frame (pink `< Back` footer + top toolbar
/// disappear and playfield dims) for visual-fallback clock start.
pub fn detect_song_start_transition(
    prev: &VisualFrameSignature,
    curr: &VisualFrameSignature,
) -> bool {
    let left_song_select = prev.song_select_footer_chroma_ratio >= 0.25
        && curr.song_select_footer_chroma_ratio < 0.10
        && curr.top_bar_luma < 28.0
        && curr.guest_overlay_pink_ratio < 0.06
        && curr.center_luma < 44.0;
    let luma_drop = prev.center_luma >= 46.0
        && curr.center_luma < 44.0
        && (prev.center_luma - curr.center_luma) >= 12.0
        && curr.top_bar_luma < 28.0
        && curr.guest_overlay_pink_ratio < 0.06
        && curr.center_pink_logo_ratio < 0.04;
    left_song_select || luma_drop
}

/// Captures a fast downsampled `160x90` frame of the bound `osu!lazer` physical viewport via
/// Win32 GDI `StretchBlt` on the DWM desktop DC. Returns `None` on non-Windows or invalid bounds.
pub fn sample_window_visual_signature(
    viewport: (i32, i32, i32, i32),
    prev_luma: Option<&[u8]>,
) -> Option<(VisualFrameSignature, Vec<u8>)> {
    #[cfg(windows)]
    {
        let bgra = win32_gdi::capture_downsampled_bgra(viewport)?;
        compute_visual_signature_from_bgra(&bgra, prev_luma)
    }
    #[cfg(not(windows))]
    {
        let _ = (viewport, prev_luma);
        None
    }
}

#[cfg(windows)]
#[allow(unsafe_code)]
mod win32_gdi {
    use super::{VISUAL_SAMPLE_H, VISUAL_SAMPLE_W};

    const SRCCOPY: u32 = 0x00CC_0020;
    const HALFTONE: i32 = 4;
    const BI_RGB: u32 = 0;
    const DIB_RGB_COLORS: u32 = 0;

    #[repr(C)]
    struct BitmapInfoHeader {
        bi_size: u32,
        bi_width: i32,
        bi_height: i32,
        bi_planes: u16,
        bi_bit_count: u16,
        bi_compression: u32,
        bi_size_image: u32,
        bi_x_pels_per_meter: i32,
        bi_y_pels_per_meter: i32,
        bi_clr_used: u32,
        bi_clr_important: u32,
    }

    #[repr(C)]
    struct BitmapInfo {
        bmi_header: BitmapInfoHeader,
        bmi_colors: [u32; 1],
    }

    #[link(name = "user32")]
    unsafe extern "system" {
        fn GetDC(hwnd: isize) -> isize;
        fn ReleaseDC(hwnd: isize, hdc: isize) -> i32;
    }

    #[link(name = "gdi32")]
    unsafe extern "system" {
        fn CreateCompatibleDC(hdc: isize) -> isize;
        fn DeleteDC(hdc: isize) -> i32;
        fn CreateCompatibleBitmap(hdc: isize, cx: i32, cy: i32) -> isize;
        fn SelectObject(hdc: isize, h: isize) -> isize;
        fn DeleteObject(ho: isize) -> i32;
        fn SetStretchBltMode(hdc: isize, mode: i32) -> i32;
        fn StretchBlt(
            hdc_dest: isize,
            x_dest: i32,
            y_dest: i32,
            w_dest: i32,
            h_dest: i32,
            hdc_src: isize,
            x_src: i32,
            y_src: i32,
            w_src: i32,
            h_src: i32,
            rop: u32,
        ) -> i32;
        fn GetDIBits(
            hdc: isize,
            hbm: isize,
            start: u32,
            c_lines: u32,
            lpv_bits: *mut core::ffi::c_void,
            lpbmi: *mut BitmapInfo,
            usage: u32,
        ) -> i32;
    }

    pub fn capture_downsampled_bgra(viewport: (i32, i32, i32, i32)) -> Option<Vec<u8>> {
        let (left, top, width, height) = viewport;
        if width <= 0 || height <= 0 {
            return None;
        }
        // SAFETY: Standard Win32 GDI screen blit into stack/heap buffer; every handle is freed.
        unsafe {
            let screen_dc = GetDC(0);
            if screen_dc == 0 {
                return None;
            }
            let mem_dc = CreateCompatibleDC(screen_dc);
            if mem_dc == 0 {
                let _ = ReleaseDC(0, screen_dc);
                return None;
            }
            let bmp =
                CreateCompatibleBitmap(screen_dc, VISUAL_SAMPLE_W as i32, VISUAL_SAMPLE_H as i32);
            if bmp == 0 {
                let _ = DeleteDC(mem_dc);
                let _ = ReleaseDC(0, screen_dc);
                return None;
            }
            let old = SelectObject(mem_dc, bmp);
            let _ = SetStretchBltMode(mem_dc, HALFTONE);
            let ok_blt = StretchBlt(
                mem_dc,
                0,
                0,
                VISUAL_SAMPLE_W as i32,
                VISUAL_SAMPLE_H as i32,
                screen_dc,
                left,
                top,
                width,
                height,
                SRCCOPY,
            );

            let mut buf = vec![0u8; VISUAL_SAMPLE_W * VISUAL_SAMPLE_H * 4];
            let mut bmi = BitmapInfo {
                bmi_header: BitmapInfoHeader {
                    bi_size: std::mem::size_of::<BitmapInfoHeader>() as u32,
                    bi_width: VISUAL_SAMPLE_W as i32,
                    bi_height: -(VISUAL_SAMPLE_H as i32), // top-down DIB
                    bi_planes: 1,
                    bi_bit_count: 32,
                    bi_compression: BI_RGB,
                    bi_size_image: 0,
                    bi_x_pels_per_meter: 0,
                    bi_y_pels_per_meter: 0,
                    bi_clr_used: 0,
                    bi_clr_important: 0,
                },
                bmi_colors: [0],
            };
            let lines = if ok_blt != 0 {
                GetDIBits(
                    mem_dc,
                    bmp,
                    0,
                    VISUAL_SAMPLE_H as u32,
                    buf.as_mut_ptr().cast(),
                    &mut bmi,
                    DIB_RGB_COLORS,
                )
            } else {
                0
            };

            let _ = SelectObject(mem_dc, old);
            let _ = DeleteObject(bmp);
            let _ = DeleteDC(mem_dc);
            let _ = ReleaseDC(0, screen_dc);

            (lines > 0).then_some(buf)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn visual_classifier_distinguishes_playing_song_select_fail_and_results() {
        let playing = VisualFrameSignature {
            width: 160,
            height: 90,
            center_luma: 9.7,
            top_bar_luma: 16.3,
            top_left_bar_luma: 48.0,
            top_right_hud_ratio: 0.08,
            right_carousel_edge_energy: 0.46,
            red_overlay_ratio: 0.0,
            guest_overlay_pink_ratio: 0.0,
            song_select_footer_chroma_ratio: 0.02,
            center_pink_logo_ratio: 0.0,
            mean_frame_delta: 6.0,
        };
        assert_eq!(
            classify_visual_scene(&playing, OsuScene::SongSelect),
            OsuScene::Playing
        );

        // Main menu with ACCOUNT LoginOverlay open MUST stay Menu (never false Playing!).
        let login_overlay = VisualFrameSignature {
            width: 160,
            height: 90,
            center_luma: 34.1,
            top_bar_luma: 41.2,
            top_left_bar_luma: 40.0,
            top_right_hud_ratio: 0.09,
            right_carousel_edge_energy: 4.9,
            red_overlay_ratio: 0.0,
            guest_overlay_pink_ratio: 0.20,
            song_select_footer_chroma_ratio: 0.0,
            center_pink_logo_ratio: 0.0,
            mean_frame_delta: 1.0,
        };
        assert_eq!(
            classify_visual_scene(&login_overlay, OsuScene::Menu),
            OsuScene::Menu
        );

        let song_select = VisualFrameSignature {
            width: 160,
            height: 90,
            center_luma: 122.0,
            top_bar_luma: 39.2,
            top_left_bar_luma: 40.0,
            top_right_hud_ratio: 0.02,
            right_carousel_edge_energy: 20.26,
            red_overlay_ratio: 0.0,
            guest_overlay_pink_ratio: 0.0,
            song_select_footer_chroma_ratio: 0.70,
            center_pink_logo_ratio: 0.05,
            mean_frame_delta: 2.0,
        };
        assert_eq!(
            classify_visual_scene(&song_select, OsuScene::Menu),
            OsuScene::SongSelect
        );
        assert!(detect_song_start_transition(&song_select, &playing));
        assert!(!detect_song_start_transition(&song_select, &login_overlay));

        let failed = VisualFrameSignature {
            width: 160,
            height: 90,
            center_luma: 58.0,
            top_bar_luma: 10.0,
            top_left_bar_luma: 12.0,
            top_right_hud_ratio: 0.01,
            right_carousel_edge_energy: 5.0,
            red_overlay_ratio: 0.42,
            guest_overlay_pink_ratio: 0.0,
            song_select_footer_chroma_ratio: 0.0,
            center_pink_logo_ratio: 0.0,
            mean_frame_delta: 18.0,
        };
        assert_eq!(
            classify_visual_scene(&failed, OsuScene::Playing),
            OsuScene::Fail
        );

        let results = VisualFrameSignature {
            width: 160,
            height: 90,
            center_luma: 112.0,
            top_bar_luma: 38.0,
            top_left_bar_luma: 40.0,
            top_right_hud_ratio: 0.03,
            right_carousel_edge_energy: 8.0,
            red_overlay_ratio: 0.0,
            guest_overlay_pink_ratio: 0.0,
            song_select_footer_chroma_ratio: 0.0,
            center_pink_logo_ratio: 0.0,
            mean_frame_delta: 30.0,
        };
        assert_eq!(
            classify_visual_scene(&results, OsuScene::Playing),
            OsuScene::Results
        );
    }

    #[test]
    fn bgra_feature_extractor_computes_expected_luma_and_red_tint() {
        let mut bgra = vec![0u8; VISUAL_SAMPLE_W * VISUAL_SAMPLE_H * 4];
        for px in bgra.as_chunks_mut::<4>().0 {
            px[0] = 20; // B
            px[1] = 20; // G
            px[2] = 220; // R
            px[3] = 255;
        }
        let (sig, luma) = compute_visual_signature_from_bgra(&bgra, None).expect("compute sig");
        assert_eq!(luma.len(), VISUAL_SAMPLE_W * VISUAL_SAMPLE_H);
        assert!(sig.red_overlay_ratio > 0.95);
        assert!((sig.center_luma - 80.0).abs() < 4.0);
    }
}
