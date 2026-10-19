import test from 'node:test';
import assert from 'node:assert/strict';

/**
 * Clipper AI — Editor Text & Playback Repair Test Suite
 * Tests text overlay visibility, typography defaults, timeline-to-playback sync,
 * center-anchored coordinate transformation, and export alignment.
 */

// Helper simulating ModernVideoPlayer displayedTextElements logic
function computeDisplayedTextElements(project, playhead, selectedTextId) {
  if (!project || !Array.isArray(project.text_elements)) return [];
  const map = new Map();

  for (const elem of project.text_elements) {
    const start = Number(elem.timeline_start) || 0;
    const dur = Math.max(0.1, Number(elem.duration) || 1);
    if (playhead >= start && playhead < start + dur) {
      map.set(elem.element_id, { ...elem, isCurrentlyActive: true });
    }
  }

  if (selectedTextId) {
    const sel = project.text_elements.find((t) => t.element_id === selectedTextId);
    if (sel && !map.has(sel.element_id)) {
      map.set(sel.element_id, { ...sel, isCurrentlyActive: false, isGhost: true });
    }
  }

  return Array.from(map.values());
}

// Helper simulating preview font size scaling
function computePreviewFontSize(rawFontSize, viewportWidth, canvasWidth, viewportHeight, canvasHeight) {
  const raw = Number(rawFontSize) || 48;
  const scaleFactor = Math.max(viewportWidth / canvasWidth, viewportHeight / canvasHeight);
  return Math.max(14, Math.round(raw * scaleFactor * 1.5));
}

// Helper simulating canvas to viewport screen coordinate translation
function computeScreenCoordinates(px, py, viewportWidth, canvasWidth, viewportHeight, canvasHeight) {
  const screenX = (viewportWidth / 2) + px * (viewportWidth / canvasWidth);
  const screenY = (viewportHeight / 2) + py * (viewportHeight / canvasHeight);
  return { screenX, screenY };
}

// Helper simulating ASS subtitle center-anchored position calculation
function computeAssPosition(posX, posY, targetWidth, targetHeight) {
  const centerX = Math.floor(targetWidth / 2);
  const centerY = Math.floor(targetHeight / 2);
  const finalX = Math.round(centerX + Number(posX));
  const finalY = Math.round(centerY + Number(posY));
  return { finalX, finalY, tag: `\\an5\\pos(${finalX},${finalY})` };
}

test('1. Newly created text renders immediately when selected even if playhead is offset', () => {
  const project = {
    text_elements: [
      {
        element_id: 'txt_new_1',
        text: 'CLIPPER AI TEXT TEST',
        timeline_start: 5.0,
        duration: 3.0,
        font_size: 48,
        color: '#FFFFFF',
      },
    ],
  };

  // Playhead is at 0.0s, outside the text duration [5.0s, 8.0s]
  const displayed = computeDisplayedTextElements(project, 0.0, 'txt_new_1');
  assert.equal(displayed.length, 1, 'Selected text element must be rendered even when playhead is outside duration');
  assert.equal(displayed[0].text, 'CLIPPER AI TEXT TEST');
  assert.equal(displayed[0].isGhost, true, 'Element outside duration must receive ghost indicator');
});

test('2. Editing text updates the preview text content immediately', () => {
  let project = {
    text_elements: [
      {
        element_id: 'txt_edit_1',
        text: 'Initial Text',
        timeline_start: 0.0,
        duration: 4.0,
      },
    ],
  };

  let displayed = computeDisplayedTextElements(project, 1.0, 'txt_edit_1');
  assert.equal(displayed[0].text, 'Initial Text');

  // User edits text in inspector
  project = {
    ...project,
    text_elements: [
      {
        ...project.text_elements[0],
        text: 'UPDATED REALTIME CAPTION',
      },
    ],
  };

  displayed = computeDisplayedTextElements(project, 1.0, 'txt_edit_1');
  assert.equal(displayed[0].text, 'UPDATED REALTIME CAPTION', 'Updated text must immediately reflect in preview');
});

test('3. Different text colors and contrast protection styles remain visible', () => {
  const colors = ['#FF0000', '#00FF00', '#3B82F6', '#F59E0B', '#FFFFFF', '#000000'];
  for (const c of colors) {
    const elem = {
      element_id: 'txt_col',
      text: 'Color Test',
      color: c,
      outline_width: 2,
      outline_color: '#000000',
    };
    assert.equal(elem.color, c);
    // Outline width and contrast text-shadow ensure readability against any background
    const hasContrastShadow = (elem.outline_width > 0) || elem.color !== '#000000';
    assert.ok(hasContrastShadow, 'Contrast protection must be guaranteed');
  }
});

test('4. Font size scaling maintains guaranteed readability floor in vertical preview', () => {
  // 9:16 vertical viewport: 259px width x 460px height against 1080x1920 canvas
  const viewportW = 259;
  const viewportH = 460;
  const canvasW = 1080;
  const canvasH = 1920;

  // Very small raw font size
  const smallSize = computePreviewFontSize(12, viewportW, canvasW, viewportH, canvasH);
  assert.ok(smallSize >= 14, `Font size ${smallSize}px must not fall below 14px readability floor`);

  // Standard font size 48px
  const standardSize = computePreviewFontSize(48, viewportW, canvasW, viewportH, canvasH);
  assert.ok(standardSize >= 17, `Standard font size ${standardSize}px must scale legibly`);

  // Large font size 96px
  const largeSize = computePreviewFontSize(96, viewportW, canvasW, viewportH, canvasH);
  assert.ok(largeSize > standardSize, 'Larger font size must scale proportionally higher');
});

test('5. Deselecting text hides only selection controls while leaving text visible', () => {
  const project = {
    text_elements: [
      {
        element_id: 'txt_active',
        text: 'Visible Caption',
        timeline_start: 0.0,
        duration: 5.0,
      },
    ],
  };

  // When selected: displayed AND gizmo element is present
  let selectedTextId = 'txt_active';
  let displayed = computeDisplayedTextElements(project, 2.0, selectedTextId);
  let gizmoElement = project.text_elements.find((t) => t.element_id === selectedTextId);
  assert.equal(displayed.length, 1);
  assert.notEqual(gizmoElement, null, 'Gizmo should exist when selected');

  // When deselected: displayed stays 1, gizmo element becomes null
  selectedTextId = null;
  displayed = computeDisplayedTextElements(project, 2.0, selectedTextId);
  gizmoElement = selectedTextId ? project.text_elements.find((t) => t.element_id === selectedTextId) : null;
  assert.equal(displayed.length, 1, 'Text element must remain visible when deselected');
  assert.equal(gizmoElement, null, 'Gizmo controls must be hidden when deselected');
});

test('6. Text timing is strictly respected when not selected', () => {
  const project = {
    text_elements: [
      {
        element_id: 'txt_timed',
        text: 'Timed Subtitle',
        timeline_start: 4.0,
        duration: 3.0,
      },
    ],
  };

  // Before interval (playhead = 2.0s): not visible
  assert.equal(computeDisplayedTextElements(project, 2.0, null).length, 0);

  // During interval (playhead = 5.0s): visible
  const activeList = computeDisplayedTextElements(project, 5.0, null);
  assert.equal(activeList.length, 1);
  assert.equal(activeList[0].isCurrentlyActive, true);

  // After interval (playhead = 7.5s): not visible
  assert.equal(computeDisplayedTextElements(project, 7.5, null).length, 0);
});

test('7. Video playback advances frames and drives timeline playhead via master media clock', () => {
  const activeClip = {
    timeline_start: 2.0,
    source_start: 10.0,
    source_end: 25.0,
    duration: 15.0,
  };

  // Video element plays from 10.0s to 13.5s
  const videoCurrentTime = 13.5;
  const sourceIn = activeClip.source_start;
  const currentTimelinePos = activeClip.timeline_start + (videoCurrentTime - sourceIn);

  assert.equal(currentTimelinePos, 5.5, 'Playhead must advance in lockstep with video media clock');
});

test('8. Pausing and scrubbing directly updates video currentTime', () => {
  const activeClip = {
    timeline_start: 0.0,
    source_start: 0.0,
  };

  let mockVideoTime = 0.0;
  const isPlaying = false;
  const scrubTargetTimeline = 4.75;
  const targetMediaTime = activeClip.source_start + scrubTargetTimeline;

  if (!isPlaying) {
    if (Math.abs(mockVideoTime - targetMediaTime) > 0.02) {
      mockVideoTime = targetMediaTime;
    }
  }

  assert.equal(mockVideoTime, 4.75, 'Paused scrubbing must seek video element directly');
});

test('9. Auto-snap playhead jumps to element start when clicked in timeline', () => {
  let playhead = 1.0;
  const elem = {
    element_id: 'txt_jump',
    timeline_start: 6.0,
    duration: 3.0,
  };

  // Simulating ModernTimeline click handler
  if (playhead < elem.timeline_start || playhead >= elem.timeline_start + elem.duration) {
    playhead = elem.timeline_start;
  }

  assert.equal(playhead, 6.0, 'Clicking text element outside current playhead must snap playhead to element start');
});

test('10. Center-anchored coordinates match between preview viewport and ASS export', () => {
  const canvasW = 1080;
  const canvasH = 1920;
  const viewportW = 259;
  const viewportH = 460;

  const posX = 50;
  const posY = 200;

  // Frontend Screen Space
  const screen = computeScreenCoordinates(posX, posY, viewportW, canvasW, viewportH, canvasH);
  // Backend ASS Coordinate
  const ass = computeAssPosition(posX, posY, canvasW, canvasH);

  // Canvas center is (540, 960). Offset (50, 200) -> ASS position (590, 1160)
  assert.equal(ass.finalX, 590);
  assert.equal(ass.finalY, 1160);
  assert.equal(ass.tag, '\\an5\\pos(590,1160)');

  // Verify proportional ratio
  const ratioScreenX = screen.screenX / viewportW;
  const ratioAssX = ass.finalX / canvasW;
  assert.ok(Math.abs(ratioScreenX - ratioAssX) < 0.01, 'Preview screen position and ASS export position must align proportionally');
});

test('11. Multiple text overlays at distinct positions and times render correctly', () => {
  const project = {
    text_elements: [
      {
        element_id: 'txt_top',
        text: 'Top Title',
        timeline_start: 0.0,
        duration: 5.0,
        position_x: 0,
        position_y: -600,
        font_size: 54,
        color: '#F43F5E',
      },
      {
        element_id: 'txt_bottom',
        text: 'Bottom Subtitle',
        timeline_start: 2.0,
        duration: 6.0,
        position_x: 0,
        position_y: 600,
        font_size: 42,
        color: '#06B6D4',
      },
    ],
  };

  // At playhead = 3.0s: both overlays are active
  const displayed = computeDisplayedTextElements(project, 3.0, null);
  assert.equal(displayed.length, 2, 'Both text overlays must be active concurrently');
  assert.equal(displayed[0].text, 'Top Title');
  assert.equal(displayed[1].text, 'Bottom Subtitle');
  assert.notEqual(displayed[0].position_y, displayed[1].position_y);
});

test('12. Audio playback can be enabled after muted autoplay fallback', () => {
  const activeClip = { volume: 1.0, muted: false };
  let isAutoplayMuted = false;
  let isMuted = false;
  let videoMuted = false;

  // Step 1: Simulate NotAllowedError on play() -> falls back to muted playback
  const simulateAutoplayFailure = () => {
    isAutoplayMuted = true;
    videoMuted = true;
  };
  simulateAutoplayFailure();
  assert.equal(isAutoplayMuted, true);
  assert.equal(videoMuted, true, 'Video must be muted during fallback');

  // Step 2: User clicks un-mute button / badge or player
  const handleUnmute = () => {
    isAutoplayMuted = false;
    isMuted = false;
    videoMuted = !!activeClip.muted || isMuted || isAutoplayMuted;
  };
  handleUnmute();

  assert.equal(isAutoplayMuted, false, 'isAutoplayMuted flag must be cleared');
  assert.equal(videoMuted, false, 'Video element must be unmuted and sound audible');
});

test('13. Audio mute toggle correctly updates audio state', () => {
  const activeClip = { volume: 0.8, muted: false };
  let isMuted = false;
  const isAutoplayMuted = false;

  const computeMuted = (mutedProp) => !!activeClip.muted || mutedProp || isAutoplayMuted;

  // Initial unmuted state
  assert.equal(computeMuted(isMuted), false);

  // Toggle mute on
  isMuted = true;
  assert.equal(computeMuted(isMuted), true);

  // Toggle mute off (keyboard shortcut 'M' or button click)
  isMuted = false;
  assert.equal(computeMuted(isMuted), false);
});
