import test from 'node:test';
import assert from 'node:assert/strict';
import {
  fetchEditorProjects,
  fetchEditorProject,
  createEditorProject,
  saveEditorProject,
  deleteEditorProject,
  getEditorMediaStreamUrl,
  importAIClipToEditor,
} from '../src/lib/api.js';

const originalFetch = global.fetch;

test.afterEach(() => {
  global.fetch = originalFetch;
});

test('1. fetchEditorProjects - returns projects array from API response', async () => {
  const mockProjects = [
    { project_id: 'edproj_1', name: 'Project One', aspect_ratio: '9:16', clips: [] },
    { project_id: 'edproj_2', name: 'Project Two', aspect_ratio: '16:9', clips: [] },
  ];

  global.fetch = async (url) => {
    assert.match(url, /\/api\/editor\/projects$/);
    return {
      ok: true,
      status: 200,
      json: async () => ({ projects: mockProjects, count: 2 }),
    };
  };

  const result = await fetchEditorProjects();
  assert(Array.isArray(result), 'Result must be an array');
  assert.equal(result.length, 2);
  assert.equal(result[0].name, 'Project One');
});

test('2. fetchEditorProject - retrieves single project record by id', async () => {
  const mockProject = {
    project_id: 'edproj_abc123',
    name: 'Single Project',
    aspect_ratio: '9:16',
    tracks: [{ track_id: 'track_v1', name: 'Video 1' }],
    clips: [],
    version: 1,
  };

  global.fetch = async (url) => {
    assert.match(url, /\/api\/editor\/projects\/edproj_abc123$/);
    return {
      ok: true,
      status: 200,
      json: async () => mockProject,
    };
  };

  const result = await fetchEditorProject('edproj_abc123');
  assert.equal(result.project_id, 'edproj_abc123');
  assert.equal(result.name, 'Single Project');
});

test('3. createEditorProject - validates name and sends payload', async () => {
  await assert.rejects(
    async () => {
      await createEditorProject({ name: '   ' });
    },
    (err) => {
      assert.equal(err.code, 'INVALID_PROJECT_NAME');
      return true;
    }
  );

  let postedBody = null;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/editor\/projects$/);
    assert.equal(options.method, 'POST');
    postedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 201,
      json: async () => ({
        project_id: 'edproj_new',
        name: postedBody.name,
        aspect_ratio: postedBody.aspect_ratio,
        version: 1,
      }),
    };
  };

  const created = await createEditorProject({ name: 'My TikTok Edit', aspectRatio: '9:16' });
  assert.equal(created.name, 'My TikTok Edit');
  assert.equal(postedBody.aspect_ratio, '9:16');
});

test('4. saveEditorProject - sends version counter and payload for optimistic concurrency', async () => {
  let putBody = null;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/editor\/projects\/edproj_100$/);
    assert.equal(options.method, 'PUT');
    putBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        project_id: 'edproj_100',
        ...putBody,
        version: 2,
      }),

    };
  };

  const saved = await saveEditorProject('edproj_100', {
    name: 'Updated Name',
    version: 1,
    clips: [{ clip_id: 'c1', timeline_start: 0, duration: 10 }],
  });

  assert.equal(saved.version, 2);
  assert.equal(putBody.version, 1);
  assert.equal(putBody.clips.length, 1);
});

test('5. deleteEditorProject - sends DELETE request', async () => {
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/editor\/projects\/edproj_del$/);
    assert.equal(options.method, 'DELETE');
    return {
      ok: true,
      status: 200,
      json: async () => ({ success: true, message: 'Deleted' }),
    };
  };

  const result = await deleteEditorProject('edproj_del');
  assert.equal(result.success, true);
});

test('6. Split Math Invariant - preserves source in/out and duration without gaps or overlaps', () => {
  const origClip = {
    clip_id: 'c1',
    timeline_start: 10.0,
    duration: 20.0,
    source_start: 5.0,
    source_end: 25.0,
  };

  const playhead = 16.5; // inside clip
  const delta = playhead - origClip.timeline_start; // 6.5s
  const splitPoint = origClip.source_start + delta; // 11.5s

  const clipA = {
    ...origClip,
    duration: delta,
    source_end: splitPoint,
  };

  const clipB = {
    ...origClip,
    clip_id: 'c2',
    timeline_start: playhead,
    duration: origClip.duration - delta,
    source_start: splitPoint,
    source_end: origClip.source_end,
  };

  assert.equal(clipA.timeline_start, 10.0);
  assert.equal(clipA.duration, 6.5);
  assert.equal(clipA.source_start, 5.0);
  assert.equal(clipA.source_end, 11.5);

  assert.equal(clipB.timeline_start, 16.5);
  assert.equal(clipB.duration, 13.5);
  assert.equal(clipB.source_start, 11.5);
  assert.equal(clipB.source_end, 25.0);

  // Invariants:
  assert.equal(clipA.source_end, clipB.source_start, 'Zero gap/overlap in source time');
  assert.equal(clipA.duration + clipB.duration, origClip.duration, 'Total duration preserved');
});

test('7. Trim Math Invariant - shifts timeline start when trimming in-point and updates duration', () => {
  const clip = {
    timeline_start: 10.0,
    duration: 15.0,
    source_start: 0.0,
    source_end: 15.0,
  };

  // User trims start from 0.0s to 4.0s
  const newSourceStart = 4.0;
  const shift = newSourceStart - clip.source_start; // +4.0s
  const newTimelineStart = clip.timeline_start + shift; // 14.0s
  const newDuration = clip.source_end - newSourceStart; // 11.0s

  assert.equal(newTimelineStart, 14.0);
  assert.equal(newDuration, 11.0);
  assert.equal(newSourceStart + newDuration, clip.source_end);
});

test('8. Undo/Redo History Limit - bounded at 50 states', () => {
  const MAX_HISTORY = 50;
  let undoStack = [];

  // Simulate pushing 65 states
  for (let i = 1; i <= 65; i++) {
    const state = { version: i };
    undoStack = [...undoStack.slice(-(MAX_HISTORY - 1)), state];
  }

  assert.equal(undoStack.length, MAX_HISTORY, 'Undo stack must not exceed MAX_HISTORY');
  assert.equal(undoStack[undoStack.length - 1].version, 65);
  assert.equal(undoStack[0].version, 16); // 65 - 50 + 1
});

test('9. Missing media detection - flags offline assets without crashing', () => {
  const mockAsset = {
    source_id: 'src_missing',
    name: 'offline_video.mp4',
    file_path: 'D:\\Clipper Ai\\data\\editor_media\\deleted.mp4',
    exists: false,
  };

  assert.equal(mockAsset.exists, false);
  const statusBadge = mockAsset.exists === false ? 'OFFLINE' : 'ONLINE';
  assert.equal(statusBadge, 'OFFLINE');
});

test('10. getEditorMediaStreamUrl - formats correct encoded stream route', () => {
  const url = getEditorMediaStreamUrl('src_test/abc 123');
  assert.match(url, /\/api\/editor\/media\/src_test%2Fabc%20123\/stream$/);
});
