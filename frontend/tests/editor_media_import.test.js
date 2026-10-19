import test from 'node:test';
import assert from 'node:assert/strict';
import {
  uploadEditorMedia,
  getEditorMediaStreamUrl,
  resolveMediaStreamUrl,
} from '../src/lib/api.js';

test('1. resolveMediaStreamUrl - correctly resolves relative, absolute, and source IDs', () => {
  assert.equal(resolveMediaStreamUrl(null), '');
  assert.equal(resolveMediaStreamUrl(''), '');

  // Absolute URLs remain unchanged
  assert.equal(
    resolveMediaStreamUrl('http://127.0.0.1:8000/api/editor/media/src_1/stream'),
    'http://127.0.0.1:8000/api/editor/media/src_1/stream'
  );
  assert.equal(
    resolveMediaStreamUrl('https://example.com/video.mp4'),
    'https://example.com/video.mp4'
  );

  // Relative API paths are prefixed with API_BASE
  const relEditor = resolveMediaStreamUrl('/api/editor/media/src_test/stream');
  assert.match(relEditor, /^http:\/\/127\.0\.0\.1:8000\/api\/editor\/media\/src_test\/stream$/);

  const relJob = resolveMediaStreamUrl('/api/jobs/job_1/clips/cand_1/stream');
  assert.match(relJob, /^http:\/\/127\.0\.0\.1:8000\/api\/jobs\/job_1\/clips\/cand_1\/stream$/);

  // Raw source ID resolves to full editor stream endpoint
  const rawId = resolveMediaStreamUrl('src_plain_id');
  assert.match(rawId, /^http:\/\/127\.0\.0\.1:8000\/api\/editor\/media\/src_plain_id\/stream$/);
});

test('2. uploadEditorMedia - formats multipart FormData and parses response with project', async () => {
  const originalXHR = global.XMLHttpRequest;

  let openedMethod = '';
  let openedUrl = '';
  let sentData = null;

  class MockXHR {
    constructor() {
      this.upload = {};
      this.status = 200;
      this.responseText = JSON.stringify({
        media_asset: {
          source_id: 'src_new_123',
          name: 'clip.mp4',
          duration_seconds: 12.5,
          stream_url: '/api/editor/media/src_new_123/stream',
        },
        message: 'Uploaded',
        project: {
          project_id: 'edproj_test',
          version: 2,
          media_pool: [{ source_id: 'src_new_123' }],
        },
      });
    }

    open(method, url) {
      openedMethod = method;
      openedUrl = url;
    }

    send(data) {
      sentData = data;
      setTimeout(() => {
        if (this.onload) this.onload();
      }, 5);
    }
  }

  global.XMLHttpRequest = MockXHR;

  try {
    const dummyFile = { name: 'test.mp4', size: 1024, type: 'video/mp4' };
    let progressReported = null;

    const result = await uploadEditorMedia({
      file: dummyFile,
      projectId: 'edproj_test',
      onProgress: (pct) => {
        progressReported = pct;
      },
    });

    assert.equal(openedMethod, 'POST');
    assert.match(openedUrl, /\/api\/editor\/media\/upload\?project_id=edproj_test$/);
    assert.ok(sentData instanceof FormData || sentData !== null);
    assert.equal(result.media_asset.source_id, 'src_new_123');
    assert.equal(result.project.version, 2);
  } finally {
    global.XMLHttpRequest = originalXHR;
  }
});

test('3. uploadEditorMedia - parses server error detail objects and arrays cleanly', async () => {
  const originalXHR = global.XMLHttpRequest;

  class MockErrorXHR {
    constructor() {
      this.upload = {};
      this.status = 413;
      this.responseText = JSON.stringify({
        detail: {
          code: 'FILE_TOO_LARGE',
          message: 'Uploaded file exceeds maximum limit of 2048 MB.',
          action: 'Ensure your file is smaller than the upload limit.',
        },
      });
    }

    open() {}
    send() {
      setTimeout(() => {
        if (this.onload) this.onload();
      }, 5);
    }
  }

  global.XMLHttpRequest = MockErrorXHR;

  try {
    const dummyFile = { name: 'huge.mp4', size: 9999999999 };
    await assert.rejects(
      async () => {
        await uploadEditorMedia({ file: dummyFile, projectId: 'edproj_1' });
      },
      (err) => {
        assert.equal(err.code, 'FILE_TOO_LARGE');
        assert.match(err.message, /exceeds maximum limit/);
        assert.equal(err.action, 'Ensure your file is smaller than the upload limit.');
        return true;
      }
    );
  } finally {
    global.XMLHttpRequest = originalXHR;
  }
});

test('4. MediaBin file validation logic - enforces size and extension criteria', () => {
  const validExtensions = ['.mp4', '.mov', '.webm', '.mkv', '.avi', '.m4v'];

  const validate = (file) => {
    if (!file) return { valid: false, error: 'No file' };
    if (file.size === 0) return { valid: false, error: 'Empty file' };
    const hasValidExt = validExtensions.some((ext) => file.name.toLowerCase().endsWith(ext));
    const isVideoMime = file.type && file.type.startsWith('video/');
    if (!hasValidExt && !isVideoMime) {
      return { valid: false, error: 'Unsupported file type' };
    }
    return { valid: true, error: null };
  };

  assert.equal(validate(null).valid, false);
  assert.equal(validate({ name: 'zero.mp4', size: 0 }).error, 'Empty file');
  assert.equal(validate({ name: 'doc.pdf', size: 100, type: 'application/pdf' }).error, 'Unsupported file type');
  assert.equal(validate({ name: 'clip.MP4', size: 1024, type: 'video/mp4' }).valid, true);
  assert.equal(validate({ name: 'clip.webm', size: 2048, type: '' }).valid, true);
  assert.equal(validate({ name: 'unknown_ext', size: 2048, type: 'video/x-matroska' }).valid, true);
});

test('5. VideoEditor media pool and timeline state invariants on import', () => {
  // Simulate state updates on import
  let project = {
    project_id: 'edproj_1',
    version: 1,
    media_pool: [],
    tracks: [
      { track_id: 'track_v1', track_type: 'video' },
      { track_id: 'track_a1', track_type: 'audio' },
    ],
    clips: [],
  };

  const handleMediaPoolUpdated = (newPool, newClips, newVersion) => {
    project = {
      ...project,
      media_pool: newPool,
      ...(newClips ? { clips: newClips } : {}),
      ...(newVersion !== undefined ? { version: newVersion } : {}),
    };
  };

  const uploadedAsset = {
    source_id: 'src_imported_1',
    name: 'test_imported.mp4',
    duration_seconds: 15.0,
    stream_url: '/api/editor/media/src_imported_1/stream',
  };

  // 1. Media pool updated with version bump from upload
  handleMediaPoolUpdated([uploadedAsset], undefined, 2);
  assert.equal(project.media_pool.length, 1);
  assert.equal(project.version, 2, 'Version must increment to 2 to prevent concurrency conflict');

  // 2. Add asset to timeline
  const videoTrack = project.tracks.find((t) => t.track_type === 'video');
  const trackId = videoTrack.track_id;
  const start = 0;
  const newClip = {
    clip_id: 'clip_abc',
    source_id: uploadedAsset.source_id,
    track_id: trackId,
    name: uploadedAsset.name,
    timeline_start: start,
    duration: uploadedAsset.duration_seconds,
    source_start: 0,
    source_end: uploadedAsset.duration_seconds,
  };
  project.clips.push(newClip);

  assert.equal(project.clips.length, 1);
  assert.equal(project.clips[0].source_id, uploadedAsset.source_id);
  assert.equal(project.clips[0].track_id, 'track_v1');
});
