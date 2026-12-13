import { describe, expect, it } from 'vitest';
import {
  DEFAULT_TRACKING_CALIBRATION,
  DEFAULT_TRACKING_SETTINGS,
  OneEuroFilter,
  TrackingFilterBank,
  createInactiveTrackingFrame,
  extractHeadPoseFromMatrix,
  isVirtualCameraLabel,
  mapBlendshapesToFrame,
  pickPreferredCamera,
  sanitizeTrackingFrame,
} from './faceTracking';

function buildRotationMatrixRowMajor(yaw: number, pitch: number, roll: number, tx = 0, ty = 0, tz = -50): number[] {
  const cy = Math.cos(yaw);
  const sy = Math.sin(yaw);
  const cp = Math.cos(pitch);
  const sp = Math.sin(pitch);
  const cr = Math.cos(roll);
  const sr = Math.sin(roll);

  // R = Ry(yaw) * Rx(pitch) * Rz(roll)
  const r00 = cy * cr + sy * sp * sr;
  const r01 = -cy * sr + sy * sp * cr;
  const r02 = sy * cp;

  const r10 = cp * sr;
  const r11 = cp * cr;
  const r12 = -sp;

  const r20 = -sy * cr + cy * sp * sr;
  const r21 = sy * sr + cy * sp * cr;
  const r22 = cy * cp;

  return [
    r00, r01, r02, tx,
    r10, r11, r12, ty,
    r20, r21, r22, tz,
    0, 0, 0, 1,
  ];
}

function buildRotationMatrixColMajor(yaw: number, pitch: number, roll: number, tx = 0, ty = 0, tz = -50): number[] {
  const m = buildRotationMatrixRowMajor(yaw, pitch, roll, tx, ty, tz);
  return [
    m[0], m[4], m[8], m[12],
    m[1], m[5], m[9], m[13],
    m[2], m[6], m[10], m[14],
    m[3], m[7], m[11], m[15],
  ];
}

describe('faceTracking utilities', () => {
  it('extracts yaw, pitch, roll and translation from both row-major and column-major 4x4 matrices', () => {
    const yaw = 0.32;
    const pitch = -0.18;
    const roll = 0.24;
    const rowMajor = buildRotationMatrixRowMajor(yaw, pitch, roll, 9, -7, -55);
    const colMajor = buildRotationMatrixColMajor(yaw, pitch, roll, 9, -7, -55);

    const parsedRow = extractHeadPoseFromMatrix(rowMajor);
    const parsedCol = extractHeadPoseFromMatrix(colMajor);

    expect(parsedRow.yaw).toBeCloseTo(yaw, 4);
    expect(parsedRow.pitch).toBeCloseTo(pitch, 4);
    expect(parsedRow.roll).toBeCloseTo(roll, 4);
    expect(parsedRow.x).toBeCloseTo(0.5, 4);
    expect(parsedRow.y).toBeCloseTo(0.5, 4);

    expect(parsedCol.yaw).toBeCloseTo(yaw, 4);
    expect(parsedCol.pitch).toBeCloseTo(pitch, 4);
    expect(parsedCol.roll).toBeCloseTo(roll, 4);
    expect(parsedCol.x).toBeCloseTo(0.5, 4);
    expect(parsedCol.y).toBeCloseTo(0.5, 4);
  });

  it('applies mirror symmetry and swaps blinkLeft/blinkRight when mirrored', () => {
    const matrix = buildRotationMatrixRowMajor(0.25, 0.15, 0.2, 4, 0, -50);
    const categories = [
      { categoryName: 'eyeBlinkLeft', score: 0.9 },
      { categoryName: 'eyeBlinkRight', score: 0.05 },
      { categoryName: 'eyeLookOutLeft', score: 0.6 },
    ];

    const mirrored = mapBlendshapesToFrame(
      { categories, matrixData: matrix },
      DEFAULT_TRACKING_CALIBRATION,
      { ...DEFAULT_TRACKING_SETTINGS, mirror: true, headSensitivity: 1.0 },
      new TrackingFilterBank(0.5),
      1000,
    ).frame;

    const unmirrored = mapBlendshapesToFrame(
      { categories, matrixData: matrix },
      DEFAULT_TRACKING_CALIBRATION,
      { ...DEFAULT_TRACKING_SETTINGS, mirror: false, headSensitivity: 1.0 },
      new TrackingFilterBank(0.5),
      1000,
    ).frame;

    expect(mirrored.head.yaw).toBeCloseTo(-unmirrored.head.yaw, 4);
    expect(mirrored.head.roll).toBeCloseTo(-unmirrored.head.roll, 4);
    expect(mirrored.head.x).toBeCloseTo(-unmirrored.head.x, 4);
    expect(mirrored.head.pitch).toBeCloseTo(unmirrored.head.pitch, 4);
    expect(mirrored.eyes.gazeX).toBeCloseTo(-unmirrored.eyes.gazeX, 4);
    expect(mirrored.eyes.blinkLeft).toBeCloseTo(unmirrored.eyes.blinkRight, 4);
    expect(mirrored.eyes.blinkRight).toBeCloseTo(unmirrored.eyes.blinkLeft, 4);
  });

  it('zeroes head pose cleanly when recenter calibration matches raw pose', () => {
    const matrix = buildRotationMatrixRowMajor(0.4, -0.22, 0.18, 6, -4, -45);
    const first = mapBlendshapesToFrame(
      { categories: [], matrixData: matrix },
      DEFAULT_TRACKING_CALIBRATION,
      DEFAULT_TRACKING_SETTINGS,
      new TrackingFilterBank(0.5),
      1000,
    );

    const recentered = mapBlendshapesToFrame(
      { categories: [], matrixData: matrix },
      first.rawPose,
      DEFAULT_TRACKING_SETTINGS,
      new TrackingFilterBank(0.5),
      1033,
    ).frame;

    expect(Math.abs(recentered.head.yaw)).toBeLessThan(1e-5);
    expect(Math.abs(recentered.head.pitch)).toBeLessThan(1e-5);
    expect(Math.abs(recentered.head.roll)).toBeLessThan(1e-5);
    expect(Math.abs(recentered.head.x)).toBeLessThan(1e-5);
    expect(Math.abs(recentered.head.y)).toBeLessThan(1e-5);
  });

  it('damps high-frequency jitter while still tracking rapid steps in OneEuroFilter', () => {
    const filter = new OneEuroFilter(1.0, 0.05, 1.0);
    const outputs: number[] = [];
    for (let i = 0; i < 20; i += 1) {
      const jitter = i % 2 === 0 ? 0.05 : -0.05;
      outputs.push(filter.filter(jitter, i * (1 / 30)));
    }
    const maxFilteredJitter = Math.max(...outputs.slice(4).map((v) => Math.abs(v)));
    expect(maxFilteredJitter).toBeLessThan(0.03);

    const stepOut = filter.filter(1.0, 21 * (1 / 30));
    expect(stepOut).toBeGreaterThan(0.2);
  });

  it('maps blendshapes to vowel weights, supports mic RMS assist, and sanitizes malformed frames', () => {
    const { frame } = mapBlendshapesToFrame(
      {
        categories: [
          { categoryName: 'jawOpen', score: 0.05 },
          { categoryName: 'mouthPucker', score: 0.7 },
          { categoryName: 'mouthSmileLeft', score: 0.8 },
          { categoryName: 'mouthSmileRight', score: 0.8 },
        ],
        matrixData: null,
      },
      DEFAULT_TRACKING_CALIBRATION,
      { ...DEFAULT_TRACKING_SETTINGS, micAssist: true },
      new TrackingFilterBank(0.4),
      2000,
      0.6,
    );

    expect(frame.mouth.open).toBeGreaterThan(0.6);
    expect(frame.mouth.ou).toBeGreaterThan(0.3);
    expect(frame.expressions.smile).toBeGreaterThan(0.8);

    const inactive = createInactiveTrackingFrame('test_src');
    expect(inactive.active).toBe(false);
    expect(inactive.source).toBe('test_src');

    const sanitized = sanitizeTrackingFrame({
      active: true,
      ts: Number.NaN,
      head: { yaw: 5, pitch: -9, roll: 'bad' },
      eyes: { blinkLeft: 2, blinkRight: -1, gazeX: -3, gazeY: 2 },
      mouth: { open: 1.8, aa: -0.2 },
    });
    expect(sanitized).not.toBeNull();
    expect(sanitized!.head.yaw).toBe(1);
    expect(sanitized!.head.pitch).toBe(-1);
    expect(sanitized!.head.roll).toBe(0);
    expect(sanitized!.eyes.blinkLeft).toBe(1);
    expect(sanitized!.eyes.blinkRight).toBe(0);
    expect(sanitized!.mouth.open).toBe(1);
    expect(sanitized!.mouth.aa).toBe(0);
    expect(sanitizeTrackingFrame(null)).toBeNull();
  });

  it('prefers physical webcams over virtual cameras unless explicitly chosen', () => {
    expect(isVirtualCameraLabel('OPPO Reno6 5G (Windows Virtual Camera)')).toBe(true);
    expect(isVirtualCameraLabel('WarudoCam')).toBe(true);
    expect(isVirtualCameraLabel('OBS Virtual Camera')).toBe(true);
    expect(isVirtualCameraLabel('Integrated Camera (30c9:0042)')).toBe(false);

    const devices = [
      { deviceId: 'virt-oppo', label: 'OPPO Reno6 5G (Windows Virtual Camera)' },
      { deviceId: 'phys-int', label: 'Integrated Camera (30c9:0042)' },
      { deviceId: 'virt-obs', label: 'OBS Virtual Camera' },
    ];
    expect(pickPreferredCamera(devices)).toBe('phys-int');
    expect(pickPreferredCamera(devices, '')).toBe('phys-int');
    expect(pickPreferredCamera(devices, 'virt-obs')).toBe('virt-obs');
    expect(pickPreferredCamera(devices, 'stale-id')).toBe('phys-int');
    expect(pickPreferredCamera([{ deviceId: 'virt-only', label: 'OBS Virtual Camera' }])).toBe(
      'virt-only',
    );
  });

  it('maps comfortable monitor-facing head rotation (~0.18 rad) to >= 0.5 normalized output', () => {
    const matrix = buildRotationMatrixRowMajor(0.18, -0.15, 0.16, 4, -3, -50);
    const { frame } = mapBlendshapesToFrame(
      { categories: [], matrixData: matrix },
      DEFAULT_TRACKING_CALIBRATION,
      DEFAULT_TRACKING_SETTINGS,
      new TrackingFilterBank(DEFAULT_TRACKING_SETTINGS.smoothing),
      1000,
    );
    expect(Math.abs(frame.head.yaw)).toBeGreaterThanOrEqual(0.5);
    expect(Math.abs(frame.head.pitch)).toBeGreaterThanOrEqual(0.5);
    expect(Math.abs(frame.head.roll)).toBeGreaterThanOrEqual(0.5);
  });
});
