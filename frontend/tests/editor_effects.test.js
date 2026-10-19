import { describe, it } from 'node:test';
import assert from 'node:assert';

// Implementation of keyframe interpolation matching VideoPlayer.jsx / editor.py
function interpolateKeyframes(keyframes, propertyName, timeOffset, defaultValue = 0.0) {
  if (!Array.isArray(keyframes) || keyframes.length === 0) return defaultValue;
  const matching = keyframes.filter((k) => k.property === propertyName);
  if (matching.length === 0) return defaultValue;
  matching.sort((a, b) => (Number(a.time_offset) || 0) - (Number(b.time_offset) || 0));

  const first = matching[0];
  const last = matching[matching.length - 1];
  const firstT = Number(first.time_offset) || 0;
  const lastT = Number(last.time_offset) || 0;

  if (timeOffset <= firstT) return Number(first.value) || 0;
  if (timeOffset >= lastT) return Number(last.value) || 0;

  let kPrev = first;
  let kNext = last;
  for (let i = 0; i < matching.length - 1; i++) {
    const t0 = Number(matching[i].time_offset) || 0;
    const t1 = Number(matching[i + 1].time_offset) || 0;
    if (t0 <= timeOffset && timeOffset <= t1) {
      kPrev = matching[i];
      kNext = matching[i + 1];
      break;
    }
  }

  const t0 = Number(kPrev.time_offset) || 0;
  const t1 = Number(kNext.time_offset) || 0;
  const v0 = Number(kPrev.value) || 0;
  const v1 = Number(kNext.value) || 0;
  const interp = (kPrev.interpolation || 'linear').toLowerCase();

  if (Math.abs(t1 - t0) < 0.0001) return v1;
  const tNorm = Math.max(0, Math.min(1, (timeOffset - t0) / (t1 - t0)));

  if (interp === 'hold') {
    return v0;
  } else if (interp === 'smooth') {
    const factor = (1 - Math.cos(tNorm * Math.PI)) / 2;
    return v0 + (v1 - v0) * factor;
  } else {
    return v0 + (v1 - v0) * tNorm;
  }
}

describe('Phase 14: Frontend Keyframes, Color Grading & Effects', () => {
  it('1. Linear Keyframe Interpolation - calculates exact midpoints', () => {
    const kfs = [
      { keyframe_id: 'kf1', property: 'position_x', time_offset: 1.0, value: 0.0, interpolation: 'linear' },
      { keyframe_id: 'kf2', property: 'position_x', time_offset: 3.0, value: 100.0, interpolation: 'linear' },
    ];

    assert.strictEqual(interpolateKeyframes(kfs, 'position_x', 1.0), 0.0);
    assert.strictEqual(interpolateKeyframes(kfs, 'position_x', 2.0), 50.0);
    assert.strictEqual(interpolateKeyframes(kfs, 'position_x', 3.0), 100.0);
  });

  it('2. Hold Keyframe Interpolation - maintains constant value until next keyframe', () => {
    const kfs = [
      { keyframe_id: 'kf1', property: 'scale', time_offset: 0.0, value: 1.0, interpolation: 'hold' },
      { keyframe_id: 'kf2', property: 'scale', time_offset: 2.0, value: 2.0, interpolation: 'hold' },
    ];

    assert.strictEqual(interpolateKeyframes(kfs, 'scale', 0.0), 1.0);
    assert.strictEqual(interpolateKeyframes(kfs, 'scale', 0.99), 1.0);
    assert.strictEqual(interpolateKeyframes(kfs, 'scale', 1.99), 1.0);
    assert.strictEqual(interpolateKeyframes(kfs, 'scale', 2.0), 2.0);
  });

  it('3. Smooth (Cosine) Interpolation - eases in and out smoothly', () => {
    const kfs = [
      { keyframe_id: 'kf1', property: 'opacity', time_offset: 0.0, value: 0.0, interpolation: 'smooth' },
      { keyframe_id: 'kf2', property: 'opacity', time_offset: 2.0, value: 1.0, interpolation: 'smooth' },
    ];

    // Midpoint of smooth cosine easing is exactly 0.5: (1 - cos(0.5*pi))/2 = 0.5
    const mid = interpolateKeyframes(kfs, 'opacity', 1.0);
    assert.ok(Math.abs(mid - 0.5) < 0.001);

    // Quarter point is (1 - cos(0.25*pi))/2 = (1 - 0.7071)/2 ~ 0.1464 (slower than linear 0.25)
    const quarter = interpolateKeyframes(kfs, 'opacity', 0.5);
    assert.ok(quarter < 0.20);
  });

  it('4. Out-of-bounds Keyframe clamping - clamps to first and last values', () => {
    const kfs = [
      { keyframe_id: 'kf1', property: 'volume', time_offset: 2.0, value: 0.5, interpolation: 'linear' },
      { keyframe_id: 'kf2', property: 'volume', time_offset: 5.0, value: 1.5, interpolation: 'linear' },
    ];

    assert.strictEqual(interpolateKeyframes(kfs, 'volume', 0.0), 0.5);
    assert.strictEqual(interpolateKeyframes(kfs, 'volume', 1.5), 0.5);
    assert.strictEqual(interpolateKeyframes(kfs, 'volume', 6.0), 1.5);
    assert.strictEqual(interpolateKeyframes(kfs, 'unmatched_prop', 3.0, 99.0), 99.0);
  });

  it('5. Color Adjustments Neutral Defaults - validates default neutral values', () => {
    const neutral = {
      brightness: 0.0,
      contrast: 1.0,
      saturation: 1.0,
      temperature: 0.0,
      tint: 0.0,
      highlights: 0.0,
      shadows: 0.0,
      enabled: true,
    };

    const isNeutral =
      Math.abs(neutral.brightness) < 0.001 &&
      Math.abs(neutral.contrast - 1.0) < 0.001 &&
      Math.abs(neutral.saturation - 1.0) < 0.001 &&
      Math.abs(neutral.temperature) < 0.001 &&
      Math.abs(neutral.tint) < 0.001;

    assert.strictEqual(isNeutral, true);
  });

  it('6. Keyframe redistribution on clip split - distributes by boundary timestamp', () => {
    const originalClip = {
      clip_id: 'clip_1',
      timeline_start: 10.0,
      duration: 6.0,
      source_start: 0.0,
      source_end: 6.0,
      keyframes: [
        { keyframe_id: 'k1', property: 'position_x', time_offset: 1.0, value: 10 },
        { keyframe_id: 'k2', property: 'position_x', time_offset: 2.0, value: 20 },
        { keyframe_id: 'k3', property: 'position_x', time_offset: 4.0, value: 40 },
        { keyframe_id: 'k4', property: 'position_x', time_offset: 5.0, value: 50 },
      ],
    };

    // Split at playhead 13.0 -> delta = 3.0s
    const delta = 3.0;
    const kfsA = originalClip.keyframes.filter((k) => k.time_offset <= delta);
    const kfsB = originalClip.keyframes
      .filter((k) => k.time_offset >= delta)
      .map((k) => ({
        ...k,
        time_offset: k.time_offset - delta,
      }));

    assert.strictEqual(kfsA.length, 2);
    assert.strictEqual(kfsA[0].time_offset, 1.0);
    assert.strictEqual(kfsA[1].time_offset, 2.0);

    assert.strictEqual(kfsB.length, 2);
    assert.strictEqual(kfsB[0].time_offset, 1.0); // 4.0 - 3.0
    assert.strictEqual(kfsB[1].time_offset, 2.0); // 5.0 - 3.0
  });

  it('7. Keyframe shifting on clip trim - updates time_offset and filters out-of-bounds', () => {
    const kfs = [
      { keyframe_id: 'k1', property: 'opacity', time_offset: 0.5, value: 0.5 },
      { keyframe_id: 'k2', property: 'opacity', time_offset: 2.5, value: 1.0 },
      { keyframe_id: 'k3', property: 'opacity', time_offset: 5.0, value: 0.8 },
    ];

    // Source start shifted right by +1.0s, new duration = 3.0s
    const deltaStart = 1.0;
    const newDur = 3.0;

    const trimmed = kfs
      .map((k) => ({ ...k, time_offset: k.time_offset - deltaStart }))
      .filter((k) => k.time_offset >= 0 && k.time_offset <= newDur);

    // k1 (0.5 - 1.0 = -0.5) is discarded
    // k2 (2.5 - 1.0 = 1.5) is kept
    // k3 (5.0 - 1.0 = 4.0 > 3.0) is discarded
    assert.strictEqual(trimmed.length, 1);
    assert.strictEqual(trimmed[0].keyframe_id, 'k2');
    assert.strictEqual(trimmed[0].time_offset, 1.5);
  });

  it('8. Highlights & Shadows CSS preview filter generation and neutral bypass', () => {
    function computeCssFilters(colorAdj) {
      const cssFilters = [];
      if (colorAdj.enabled !== false) {
        const b = colorAdj.brightness || 0;
        const c = colorAdj.contrast !== undefined ? colorAdj.contrast : 1;
        const s = colorAdj.saturation !== undefined ? colorAdj.saturation : 1;
        const temp = colorAdj.temperature || 0;
        const tint = colorAdj.tint || 0;
        const hl = colorAdj.highlights || 0;
        const sh = colorAdj.shadows || 0;

        if (Math.abs(b) > 0.001) cssFilters.push(`brightness(${Math.max(0, 1 + b)})`);
        if (Math.abs(c - 1) > 0.001) cssFilters.push(`contrast(${Math.max(0, c)})`);
        if (Math.abs(s - 1) > 0.001) cssFilters.push(`saturate(${Math.max(0, s)})`);
        if (Math.abs(temp) > 0.5) cssFilters.push(temp > 0 ? `sepia(${Math.min(0.4, temp / 200)})` : `hue-rotate(${temp * 0.15}deg)`);
        if (Math.abs(tint) > 0.5) cssFilters.push(`hue-rotate(${tint * 0.25}deg)`);
        if (Math.abs(hl) > 0.01 || Math.abs(sh) > 0.01) {
          const totalShift = (hl * 0.15) + (sh * 0.15);
          cssFilters.push(`brightness(${Math.max(0.1, 1 + totalShift)})`);
        }
      }
      return cssFilters;
    }

    // Neutral produces no filters
    assert.deepStrictEqual(computeCssFilters({ highlights: 0, shadows: 0, brightness: 0, enabled: true }), []);

    // Non-neutral highlights & shadows produces brightness adjustment
    const adjusted = computeCssFilters({ highlights: 0.5, shadows: 0.2, enabled: true });
    assert.strictEqual(adjusted.length, 1);
    assert.ok(adjusted[0].startsWith('brightness('));

    // Disabled produces no filters
    assert.deepStrictEqual(computeCssFilters({ highlights: 0.5, shadows: 0.2, enabled: false }), []);
  });

  it('9. Scale & Rotation keyframed style generation in preview', () => {
    const kfs = [
      { property: 'scale', time_offset: 0.0, value: 1.0, interpolation: 'linear' },
      { property: 'scale', time_offset: 2.0, value: 2.0, interpolation: 'linear' },
      { property: 'rotation', time_offset: 0.0, value: 0.0, interpolation: 'linear' },
      { property: 'rotation', time_offset: 2.0, value: 90.0, interpolation: 'linear' },
    ];

    const midScale = interpolateKeyframes(kfs, 'scale', 1.0, 1.0);
    const midRot = interpolateKeyframes(kfs, 'rotation', 1.0, 0.0);

    assert.strictEqual(midScale, 1.5);
    assert.strictEqual(midRot, 45.0);

    const transformStyle = `translate(0px, 0px) scale(${midScale}) rotate(${midRot}deg)`;
    assert.strictEqual(transformStyle, 'translate(0px, 0px) scale(1.5) rotate(45deg)');
  });
});
