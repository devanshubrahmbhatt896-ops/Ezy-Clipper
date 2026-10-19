import test from 'node:test';
import assert from 'node:assert/strict';
import {
  startEditorRender,
  fetchEditorRenderStatus,
  fetchEditorRenders,
  cancelEditorRender,
  retryEditorRender,
  getEditorRenderDownloadUrl,
} from '../src/lib/api.js';

test('1. startEditorRender - sends expected_version and settings payload', async (t) => {
  const origFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = origFetch; });

  let capturedUrl = '';
  let capturedBody = null;

  globalThis.fetch = async (url, opts) => {
    capturedUrl = url;
    capturedBody = JSON.parse(opts.body);
    return {
      ok: true,
      status: 202,
      json: async () => ({
        render_id: 'rnd_test123',
        project_id: 'edproj_1',
        project_version: 3,
        status: 'queued',
        stage: 'Queued for multitrack render',
        progress: 0.0,
      }),
    };
  };

  const res = await startEditorRender('edproj_1', 3, {
    width: 1080,
    height: 1920,
    fps: 30,
    encoder: 'auto',
    burn_captions: true,
  });

  assert.ok(capturedUrl.endsWith('/api/editor/projects/edproj_1/render'));
  assert.equal(capturedBody.expected_version, 3);
  assert.equal(capturedBody.settings.width, 1080);
  assert.equal(capturedBody.settings.height, 1920);
  assert.equal(capturedBody.settings.fps, 30);
  assert.equal(capturedBody.settings.burn_captions, true);
  assert.equal(res.render_id, 'rnd_test123');
  assert.equal(res.status, 'queued');
});

test('2. fetchEditorRenderStatus - retrieves progress and download URL when completed', async (t) => {
  const origFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = origFetch; });

  globalThis.fetch = async (url) => {
    assert.ok(url.endsWith('/api/editor/projects/edproj_1/render/rnd_abc'));
    return {
      ok: true,
      status: 200,
      json: async () => ({
        render_id: 'rnd_abc',
        project_id: 'edproj_1',
        project_version: 2,
        status: 'completed',
        stage: 'Render completed successfully',
        progress: 1.0,
        output_path: '/path/to/export.mp4',
        download_url: '/api/editor/projects/edproj_1/render/rnd_abc/download',
        file_size_bytes: 4500000,
        duration_seconds: 15.5,
        encoder_used: 'h264_nvenc',
      }),
    };
  };

  const status = await fetchEditorRenderStatus('edproj_1', 'rnd_abc');
  assert.equal(status.status, 'completed');
  assert.equal(status.progress, 1.0);
  assert.equal(status.encoder_used, 'h264_nvenc');
  assert.ok(status.download_url);
});

test('3. fetchEditorRenders - lists all render jobs for project', async (t) => {
  const origFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = origFetch; });

  globalThis.fetch = async (url) => {
    assert.ok(url.endsWith('/api/editor/projects/edproj_1/renders'));
    return {
      ok: true,
      status: 200,
      json: async () => ({
        renders: [
          { render_id: 'rnd_1', status: 'completed' },
          { render_id: 'rnd_2', status: 'failed' },
        ],
        count: 2,
      }),
    };
  };

  const list = await fetchEditorRenders('edproj_1');
  assert.equal(list.length, 2);
  assert.equal(list[0].render_id, 'rnd_1');
});

test('4. cancelEditorRender - sends cancel request and parses response', async (t) => {
  const origFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = origFetch; });

  let calledMethod = '';
  globalThis.fetch = async (url, opts) => {
    calledMethod = opts.method;
    assert.ok(url.endsWith('/api/editor/projects/edproj_1/render/rnd_active/cancel'));
    return {
      ok: true,
      status: 200,
      json: async () => ({
        success: true,
        render_id: 'rnd_active',
        message: 'Render cancellation requested.',
      }),
    };
  };

  const res = await cancelEditorRender('edproj_1', 'rnd_active');
  assert.equal(calledMethod, 'POST');
  assert.equal(res.success, true);
  assert.equal(res.render_id, 'rnd_active');
});

test('5. retryEditorRender - dispatches retry request', async (t) => {
  const origFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = origFetch; });

  globalThis.fetch = async (url, opts) => {
    assert.equal(opts.method, 'POST');
    assert.ok(url.endsWith('/api/editor/projects/edproj_1/render/rnd_fail/retry'));
    return {
      ok: true,
      status: 200,
      json: async () => ({
        render_id: 'rnd_fail',
        status: 'queued',
        stage: 'Queued for retry',
        progress: 0.0,
      }),
    };
  };

  const res = await retryEditorRender('edproj_1', 'rnd_fail');
  assert.equal(res.status, 'queued');
});

test('6. getEditorRenderDownloadUrl - constructs valid download URL', () => {
  const url = getEditorRenderDownloadUrl('proj_abc', 'rnd_123');
  assert.ok(url.endsWith('/api/editor/projects/proj_abc/render/rnd_123/download'));
});

test('7. Error handling - raises structured error on VERSION_CONFLICT (HTTP 409)', async (t) => {
  const origFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = origFetch; });

  globalThis.fetch = async () => ({
    ok: false,
    status: 409,
    json: async () => ({
      detail: {
        code: 'VERSION_CONFLICT',
        message: 'Project version mismatch (expected 2, current 3).',
        action: 'Save or refresh the project before rendering.',
      },
    }),
  });

  await assert.rejects(
    async () => {
      await startEditorRender('proj_1', 2);
    },
    (err) => {
      assert.equal(err.code, 'VERSION_CONFLICT');
      assert.equal(err.status, 409);
      assert.match(err.message, /version mismatch/i);
      return true;
    }
  );
});
