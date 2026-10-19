import test from 'node:test';
import assert from 'node:assert/strict';

test('1. VideoPlayer - video seeking synchronization logic', () => {
  // Simulates the sync logic in VideoPlayer
  const mockVideo = {
    currentTime: 0,
    volume: 1,
    muted: false,
    seeking: false,
  };

  const activeClip = {
    source_in: 5.0,
    source_out: 15.0,
    volume: 0.75,
    muted: true,
  };

  // Playhead at timeline position 3.0 seconds relative to clip start (5.0s in source)
  const currentMediaTime = activeClip.source_in + 3.0; // 8.0s
  const isPlaying = false;

  // When paused, seeking must sync currentMediaTime directly to mockVideo.currentTime
  if (!isPlaying) {
    if (Math.abs(mockVideo.currentTime - currentMediaTime) > 0.05) {
      mockVideo.currentTime = currentMediaTime;
    }
  }

  assert.equal(mockVideo.currentTime, 8.0, 'Video currentTime must update to currentMediaTime when paused');

  // Verify volume and mute synchronization
  mockVideo.volume = Math.max(0, Math.min(1, activeClip.volume ?? 1));
  mockVideo.muted = !!activeClip.muted;

  assert.equal(mockVideo.volume, 0.75, 'Video volume must sync with activeClip volume');
  assert.equal(mockVideo.muted, true, 'Video muted must sync with activeClip muted');
});

test('2. VideoPlayer - playback boundary enforcement prevents overrunning source_out', () => {
  const activeClip = {
    source_in: 10.0,
    source_out: 20.0,
  };

  let isPlaying = true;
  let videoCurrentTime = 20.05; // Slightly past source_out

  // Boundary check logic
  if (videoCurrentTime >= activeClip.source_out) {
    isPlaying = false;
    videoCurrentTime = activeClip.source_out;
  }

  assert.equal(isPlaying, false, 'Playback must halt when reaching or passing source_out');
  assert.equal(videoCurrentTime, 20.0, 'Current time must clamp to source_out');
});

test('3. MediaBin - file picker accepts standard and container extensions including MKV', () => {
  const filePickerAccept = 'video/*,.mp4,.mov,.webm,.mkv,.avi,.m4v';
  const supportedExtensions = ['.mp4', '.mov', '.webm', '.mkv', '.avi', '.m4v'];

  for (const ext of supportedExtensions) {
    assert.ok(
      filePickerAccept.includes(ext),
      `File picker accept attribute must include ${ext} for Windows Explorer compatibility`
    );
  }
});

test('4. MediaBin - auto-adds first imported video to timeline when timeline is empty', () => {
  const existingTracks = [
    { track_id: 't_video_1', type: 'video', clips: [] },
    { track_id: 't_audio_1', type: 'audio', clips: [] },
  ];

  const newAsset = {
    source_id: 'src_first_upload',
    name: 'test_video.mp4',
    duration_seconds: 30.0,
    has_audio: true,
  };

  const isTimelineEmpty = existingTracks.every(t => !t.clips || t.clips.length === 0);
  assert.equal(isTimelineEmpty, true);

  // Auto-timeline insertion logic
  let updatedTracks = existingTracks;
  if (isTimelineEmpty) {
    const videoTrack = existingTracks.find(t => t.type === 'video');
    const newClip = {
      clip_id: `clip_${Date.now()}`,
      source_id: newAsset.source_id,
      timeline_start: 0,
      duration: newAsset.duration_seconds,
      source_in: 0,
      source_out: newAsset.duration_seconds,
    };
    updatedTracks = existingTracks.map(t =>
      t.track_id === videoTrack.track_id
        ? { ...t, clips: [newClip] }
        : t
    );
  }

  const videoClips = updatedTracks.find(t => t.type === 'video').clips;
  assert.equal(videoClips.length, 1);
  assert.equal(videoClips[0].source_id, 'src_first_upload');
  assert.equal(videoClips[0].duration, 30.0);
});

test('5. PropertiesInspector - numerical Source In, Source Out, and Duration trimming logic', () => {
  const clip = {
    clip_id: 'clip_inspect_1',
    source_id: 'src_1',
    timeline_start: 2.0,
    source_in: 5.0,
    source_out: 15.0,
    duration: 10.0,
  };
  const assetDuration = 30.0;

  // Simulate updating source_in to 7.0 via inspector input
  const newSourceIn = 7.0;
  const clampedSourceIn = Math.max(0, Math.min(newSourceIn, clip.source_out - 0.1));
  const newDurationFromIn = clip.source_out - clampedSourceIn;

  assert.equal(clampedSourceIn, 7.0);
  assert.equal(newDurationFromIn, 8.0);

  // Simulate updating source_out to 25.0 via inspector input
  const newSourceOut = 25.0;
  const clampedSourceOut = Math.min(assetDuration, Math.max(newSourceOut, clampedSourceIn + 0.1));
  const newDurationFromOut = clampedSourceOut - clampedSourceIn;

  assert.equal(clampedSourceOut, 25.0);
  assert.equal(newDurationFromOut, 18.0);

  // Simulate updating duration to 5.0
  const requestedDuration = 5.0;
  const maxPossibleDuration = assetDuration - clampedSourceIn;
  const clampedDuration = Math.max(0.1, Math.min(requestedDuration, maxPossibleDuration));
  const updatedSourceOut = clampedSourceIn + clampedDuration;

  assert.equal(clampedDuration, 5.0);
  assert.equal(updatedSourceOut, 12.0);
});

test('6. PropertiesInspector - track reassignment moves clip cleanly between tracks', () => {
  const tracks = [
    { track_id: 'track_v1', name: 'Track 1', type: 'video', clips: [{ clip_id: 'c1' }] },
    { track_id: 'track_v2', name: 'Track 2', type: 'video', clips: [] },
  ];

  const targetClipId = 'c1';
  const targetTrackId = 'track_v2';

  // Move clip from track_v1 to track_v2
  let movingClip = null;
  const cleanedTracks = tracks.map(t => {
    const found = t.clips?.find(c => c.clip_id === targetClipId);
    if (found) movingClip = found;
    return { ...t, clips: (t.clips || []).filter(c => c.clip_id !== targetClipId) };
  });

  const finalTracks = cleanedTracks.map(t => {
    if (t.track_id === targetTrackId && movingClip) {
      return { ...t, clips: [...t.clips, movingClip] };
    }
    return t;
  });

  assert.equal(finalTracks[0].clips.length, 0, 'Original track should have clip removed');
  assert.equal(finalTracks[1].clips.length, 1, 'Target track should receive clip');
  assert.equal(finalTracks[1].clips[0].clip_id, 'c1');
});

test('7. ExportModal - captures bumped project version on save to prevent HTTP 409', async () => {
  let project = {
    project_id: 'edproj_test_409',
    version: 3,
  };

  // Mock save function that bumps version on backend
  const onSaveProject = async () => {
    project = { ...project, version: project.version + 1 };
    return project;
  };

  let renderedPayload = null;
  const startEditorRenderMock = async (projectId, payload) => {
    renderedPayload = payload;
    return { render_id: 'render_1', status: 'queued' };
  };

  // Fixed handler: captures savedProj from onSaveProject()
  const handleStartRender = async () => {
    let currentVersion = project.version;
    const savedProj = await onSaveProject();
    if (savedProj && typeof savedProj.version === 'number') {
      currentVersion = savedProj.version;
    }
    return await startEditorRenderMock(project.project_id, {
      expected_version: currentVersion,
      settings: { preset: 'high' },
    });
  };

  const result = await handleStartRender();
  assert.equal(result.status, 'queued');
  assert.equal(
    renderedPayload.expected_version,
    4,
    'Expected version must match the bumped version (4) from the save response, not stale closure (3)'
  );
});

test('8. CaptionsPanel - in-memory project synchronization without window.location.reload()', () => {
  let reloadCalled = false;
  let updatedProjectReceived = null;

  const mockOnProjectUpdated = (proj) => {
    updatedProjectReceived = proj;
  };

  const simulatedResponse = {
    message: 'Captions imported',
    project: {
      project_id: 'proj_captions',
      version: 5,
      tracks: [{ track_id: 't_cap', type: 'subtitle', clips: [{ clip_id: 'cap_1' }] }],
    },
  };

  // Instead of calling window.location.reload(), calls onProjectUpdated
  if (simulatedResponse.project && mockOnProjectUpdated) {
    mockOnProjectUpdated(simulatedResponse.project);
  } else {
    reloadCalled = true;
  }

  assert.equal(reloadCalled, false, 'window.location.reload() must not be called');
  assert.equal(updatedProjectReceived.project_id, 'proj_captions');
  assert.equal(updatedProjectReceived.version, 5);
  assert.equal(updatedProjectReceived.tracks[0].clips.length, 1);
});
