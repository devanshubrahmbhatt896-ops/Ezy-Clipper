import test from 'node:test';
import assert from 'node:assert/strict';
import {
  importVideoFromUrl,
  rerenderClip,
  fetchClipFraming,
} from '../src/lib/api.js';

const originalFetch = global.fetch;

test.afterEach(() => {
  global.fetch = originalFetch;
});

test('1. importVideoFromUrl sends smart_framing=true by default', async () => {
  let capturedBody = null;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/jobs\/from-url$/);
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 202,
      json: async () => ({ job_id: 'job_url_test', status: 'downloading' }),
    };
  };

  const result = await importVideoFromUrl({
    url: 'https://example.com/video.mp4',
    durations: [30],
    aspectRatio: '9:16',
    captionStyle: 'clean',
  });

  assert.equal(result.job_id, 'job_url_test');
  assert.equal(capturedBody?.smart_framing, true);
});

test('2. importVideoFromUrl honors explicit smartFraming=false setting', async () => {
  let capturedBody = null;
  global.fetch = async (url, options) => {
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 202,
      json: async () => ({ job_id: 'job_center_test', status: 'downloading' }),
    };
  };

  await importVideoFromUrl({
    url: 'https://example.com/video.mp4',
    smartFraming: false,
  });

  assert.equal(capturedBody?.smart_framing, false);
});

test('3. rerenderClip passes smart_framing option to endpoint', async () => {
  let capturedBody = null;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/jobs\/job_123\/clips\/cand_1\/render$/);
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({ status: 'rendered', job_id: 'job_123', clip_id: 'cand_1' }),
    };
  };

  const res = await rerenderClip('job_123', 'cand_1', {
    aspectRatio: '9:16',
    smartFraming: false,
    force: true,
  });

  assert.equal(res.ok, true);
  assert.equal(capturedBody?.smart_framing, false);
  assert.equal(capturedBody?.force, true);
});

test('4. fetchClipFraming retrieves framing metadata and coordinates', async () => {
  global.fetch = async (url) => {
    assert.match(url, /\/api\/jobs\/job_123\/clips\/cand_1\/framing$/);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        mode: 'smart_static',
        has_subject: true,
        norm_x: 0.35,
        crop_x: 240,
        crop_y: 0,
      }),
    };
  };

  const res = await fetchClipFraming('job_123', 'cand_1');
  assert.equal(res.ok, true);
  assert.equal(res.data.mode, 'smart_static');
  assert.equal(res.data.crop_x, 240);
});
