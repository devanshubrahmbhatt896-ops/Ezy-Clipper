import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  getJobExportPackageUrl,
  fetchStorageStats,
  cleanupStorage,
  rerenderClip,
} from '../src/lib/api.js';

test('1. getJobExportPackageUrl constructs correct download URL with options', () => {
  const url1 = getJobExportPackageUrl('job_test_123');
  assert.ok(url1.includes('/api/jobs/job_test_123/export-package'), 'Contains endpoint path');

  const url2 = getJobExportPackageUrl('job_test_123', {
    clipIds: ['cand_1', 'cand_2'],
    includeTranscript: false,
    includeThumbnails: false,
  });
  assert.ok(url2.includes('clip_ids=cand_1%2Ccand_2'), 'Encodes clip_ids query param');
  assert.ok(url2.includes('include_transcript=false'), 'Includes transcript flag');
  assert.ok(url2.includes('include_thumbnails=false'), 'Includes thumbnails flag');
});

test('2. rerenderClip dispatches start_seconds and end_seconds for timeline trimming', async () => {
  let capturedUrl = null;
  let capturedBody = null;

  globalThis.fetch = async (url, options) => {
    capturedUrl = url;
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        status: 'rendered',
        job_id: 'job_456',
        clip_id: 'cand_1',
        metadata: {
          start_seconds: 12.5,
          end_seconds: 35.0,
          duration_seconds: 22.5,
          is_trimmed: true,
        },
      }),
    };
  };

  const res = await rerenderClip('job_456', 'cand_1', {
    aspectRatio: '9:16',
    captionStyle: 'clean',
    startSeconds: 12.5,
    endSeconds: 35.0,
  });

  assert.equal(res.ok, true);
  assert.ok(capturedUrl.includes('/api/jobs/job_456/clips/cand_1/render'));
  assert.equal(capturedBody.start_seconds, 12.5);
  assert.equal(capturedBody.end_seconds, 35.0);
  assert.equal(res.data.metadata.is_trimmed, true);
});

test('3. fetchStorageStats requests /api/storage/stats', async () => {
  let calledUrl = null;

  globalThis.fetch = async (url) => {
    calledUrl = url;
    return {
      ok: true,
      status: 200,
      json: async () => ({
        total_used_bytes: 524288000,
        volume: { total_bytes: 1000000000, free_bytes: 475712000, used_bytes: 524288000 },
        breakdown: { jobs_bytes: 1000, projects_bytes: 2000, temp_artifacts_bytes: 500 },
        counts: { total_jobs: 5, active_jobs: 0, temp_files: 2 },
      }),
    };
  };

  const data = await fetchStorageStats();
  assert.ok(calledUrl.endsWith('/api/storage/stats'));
  assert.equal(data.total_used_bytes, 524288000);
});

test('4. cleanupStorage sends options and dry_run flag to /api/storage/cleanup', async () => {
  let capturedBody = null;

  globalThis.fetch = async (url, options) => {
    capturedBody = JSON.parse(options.body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        success: true,
        dry_run: true,
        reclaimed_bytes: 1024,
        deleted_files_count: 3,
        deleted_dirs_count: 0,
        message: 'Dry run completed',
      }),
    };
  };

  const res = await cleanupStorage({ cleanTemp: true, cleanFailedJobs: false, dryRun: true });
  assert.equal(res.success, true);
  assert.equal(capturedBody.dry_run, true);
  assert.equal(capturedBody.clean_temp, true);
});
