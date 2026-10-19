import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fetchHealth, fetchHardwareInfo, cleanupStorage } from '../src/lib/api.js';

test('1. fetchHealth parses version 0.2.0 and model_cached field', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    assert.match(url.toString(), /\/api\/health/);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        status: 'ok',
        version: '0.2.0',
        ffmpeg_available: true,
        ffprobe_available: true,
        storage_writable: true,
        transcription_model: 'faster-whisper-small',
        model_cached: true,
      }),
    };
  };

  try {
    const res = await fetchHealth();
    assert.equal(res.connected, true);
    assert.equal(res.data.version, '0.2.0');
    assert.equal(res.data.model_cached, true);
    assert.equal(res.data.transcription_model, 'faster-whisper-small');
  } finally {
    global.fetch = originalFetch;
  }
});

test('2. fetchHardwareInfo returns version, model_cached, and CPU fallback details', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    assert.match(url.toString(), /\/api\/system\/hardware/);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        gpu_detected: true,
        gpu_name: 'NVIDIA RTX 3050',
        cuda_device_count: 1,
        ctranslate2_cuda_supported: false,
        cuda_available: false,
        supported_modes: ['auto', 'cpu', 'gpu'],
        recommended_mode: 'cpu',
        active_device: 'cpu',
        active_compute_type: 'int8',
        detected_device: 'CPU (Multi-Core)',
        transcription_model: 'faster-whisper-small',
        model_cached: true,
        version: '0.2.0',
        details: 'GPU detected, running on multi-core CPU (int8 quantization).',
      }),
    };
  };

  try {
    const res = await fetchHardwareInfo();
    assert.equal(res.ok, true);
    assert.equal(res.data.version, '0.2.0');
    assert.equal(res.data.model_cached, true);
    assert.equal(res.data.active_device, 'cpu');
    assert.equal(res.data.cuda_available, false);
  } finally {
    global.fetch = originalFetch;
  }
});

test('3. cleanupStorage dispatches correct options for dryRun and live execution', async () => {
  const originalFetch = global.fetch;
  const calls = [];

  global.fetch = async (url, options) => {
    assert.match(url.toString(), /\/api\/storage\/cleanup/);
    const body = JSON.parse(options.body);
    calls.push(body);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        success: true,
        cleaned_bytes: body.dry_run ? 0 : 1024,
        dry_run: body.dry_run,
        message: body.dry_run ? 'Dry run completed.' : 'Storage cleanup complete.',
      }),
    };
  };

  try {
    // 1. Dry run
    const dryRes = await cleanupStorage({ cleanTemp: true, dryRun: true });
    assert.equal(dryRes.dry_run, true);
    assert.equal(calls[0].dry_run, true);

    // 2. Live destructive cleanup
    const liveRes = await cleanupStorage({ cleanTemp: true, dryRun: false });
    assert.equal(liveRes.dry_run, false);
    assert.equal(calls[1].dry_run, false);
  } finally {
    global.fetch = originalFetch;
  }
});
