import test from 'node:test';
import assert from 'node:assert/strict';

import {
  updateClipMetadata,
  reselectCandidates,
} from '../src/lib/api.js';

test('Phase 5 API: updateClipMetadata dispatches PATCH request with creator metadata', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  let capturedUrl = null;
  let capturedOptions = null;

  globalThis.fetch = async (url, options) => {
    capturedUrl = url;
    capturedOptions = options;
    return {
      ok: true,
      status: 200,
      json: async () => ({
        success: true,
        candidate_id: 'cand_01',
        title: 'Custom Awesome Title',
        description: 'Engaging custom description',
        hashtags: ['#ai', '#highlights'],
        target_platform: 'youtube_shorts',
        aspect_ratio: '9:16',
      }),
    };
  };

  const payload = {
    title: 'Custom Awesome Title',
    description: 'Engaging custom description',
    hashtags: ['#ai', '#highlights'],
    target_platform: 'youtube_shorts',
    aspect_ratio: '9:16',
  };

  const result = await updateClipMetadata('job_123', 'cand_01', payload);

  assert.ok(capturedUrl.includes('/api/jobs/job_123/clips/cand_01/metadata'));
  assert.equal(capturedOptions.method, 'PATCH');
  assert.equal(capturedOptions.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(capturedOptions.body), payload);
  assert.equal(result.success, true);
  assert.equal(result.title, 'Custom Awesome Title');
});

test('Phase 5 API: reselectCandidates dispatches POST request with updated options', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = originalFetch;
  });

  let capturedUrl = null;
  let capturedOptions = null;

  globalThis.fetch = async (url, options) => {
    capturedUrl = url;
    capturedOptions = options;
    return {
      ok: true,
      status: 200,
      json: async () => ({
        job_id: 'job_456',
        candidate_count: 5,
        candidates: [
          {
            candidate_id: 'cand_01',
            score: 0.88,
            suggested_title: 'Unbelievable Innovation In Tech',
            score_breakdown: { hook: 0.9, context: 0.85, conclusion: 0.8, cadence: 0.75, insight: 0.9, duration_fit: 1.0 },
          },
        ],
      }),
    };
  };

  const opts = {
    target_clip_count: 5,
    durations: [30, 45],
    instructions: 'extract the best technical takeaways',
  };

  const result = await reselectCandidates('job_456', opts);

  assert.ok(capturedUrl.includes('/api/jobs/job_456/candidates/reselect'));
  assert.equal(capturedOptions.method, 'POST');
  assert.equal(capturedOptions.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(capturedOptions.body), opts);
  assert.equal(result.job_id, 'job_456');
  assert.equal(result.candidate_count, 5);
});
