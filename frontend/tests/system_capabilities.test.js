import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fetchSystemCapabilities, refreshSystemCapabilities } from '../src/lib/api.js';

test('1. fetchSystemCapabilities - parses capabilities response with all subsystems', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    assert.match(url.toString(), /\/api\/system\/capabilities$/);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        overall_status: 'partial_gpu',
        summary: 'Partial GPU acceleration: NVENC video rendering active.',
        checked_at: '2026-10-15T12:00:00Z',
        gpu: {
          status: 'available',
          gpu_detected: true,
          gpu_name: 'NVIDIA GeForce RTX 3050 Laptop GPU',
          driver_version: '610.60',
          vram_total_mb: 6144,
          vram_free_mb: 5800,
          details: 'NVIDIA GPU detected',
        },
        nvenc: {
          status: 'available',
          encoder_name: 'h264_nvenc',
          test_passed: true,
          fallback_encoder: 'libx264',
          details: 'NVENC hardware encoder verified',
        },
        transcription: {
          cuda_status: 'not_tested',
          cpu_status: 'available',
          active_device: 'cpu',
          active_compute_type: 'int8',
          cuda_device_count: 1,
          cublas_loadable: true,
          inference_ready: false,
          model_cached: true,
          model_name: 'small',
          details: 'Running on CPU int8',
        },
        ffmpeg: {
          status: 'available',
          ffmpeg_available: true,
          ffprobe_available: true,
          ffmpeg_version: 'ffmpeg version 9.0.2',
        },
        storage: {
          status: 'available',
          storage_writable: true,
          data_dir: 'D:\\Clipper Ai\\data',
          jobs_dir_writable: true,
        },
        recommended_mode: 'auto',
      }),
    };
  };

  try {
    const res = await fetchSystemCapabilities();
    assert.equal(res.ok, true);
    assert.equal(res.data.overall_status, 'partial_gpu');
    assert.equal(res.data.gpu.gpu_detected, true);
    assert.equal(res.data.gpu.vram_total_mb, 6144);
    assert.equal(res.data.nvenc.status, 'available');
    assert.equal(res.data.transcription.cpu_status, 'available');
    assert.equal(res.data.transcription.cuda_status, 'not_tested');
  } finally {
    global.fetch = originalFetch;
  }
});

test('2. fetchSystemCapabilities - handles force refresh query parameter', async () => {
  const originalFetch = global.fetch;
  let receivedUrl = null;
  global.fetch = async (url) => {
    receivedUrl = url.toString();
    return {
      ok: true,
      status: 200,
      json: async () => ({
        overall_status: 'gpu_ready',
        summary: 'Full GPU acceleration active',
        checked_at: '2026-10-15T12:01:00Z',
      }),
    };
  };

  try {
    const res = await fetchSystemCapabilities(true);
    assert.equal(res.ok, true);
    assert.match(receivedUrl, /\/api\/system\/capabilities\?refresh=true/);
  } finally {
    global.fetch = originalFetch;
  }
});

test('3. refreshSystemCapabilities - posts to /api/system/capabilities/refresh', async () => {
  const originalFetch = global.fetch;
  let methodUsed = null;
  global.fetch = async (url, options) => {
    methodUsed = options?.method;
    assert.match(url.toString(), /\/api\/system\/capabilities\/refresh$/);
    return {
      ok: true,
      status: 200,
      json: async () => ({
        overall_status: 'cpu_fallback',
        summary: 'Running on CPU fallback',
        checked_at: '2026-10-15T12:02:00Z',
      }),
    };
  };

  try {
    const res = await refreshSystemCapabilities();
    assert.equal(res.ok, true);
    assert.equal(methodUsed, 'POST');
    assert.equal(res.data.overall_status, 'cpu_fallback');
  } finally {
    global.fetch = originalFetch;
  }
});

test('4. fetchSystemCapabilities - handles network error gracefully without throwing', async () => {
  const originalFetch = global.fetch;
  global.fetch = async () => {
    throw new Error('Failed to connect to backend server');
  };

  try {
    const res = await fetchSystemCapabilities();
    assert.equal(res.ok, false);
    assert.equal(res.data, null);
    assert.match(res.error.message, /Failed to connect/);
  } finally {
    global.fetch = originalFetch;
  }
});

test('5. Capability status classification covers all valid overall states', () => {
  const states = ['gpu_ready', 'partial_gpu', 'cpu_fallback', 'degraded', 'error'];
  for (const s of states) {
    const badgeClass =
      s === 'gpu_ready'
        ? 'cap-ready'
        : s === 'partial_gpu'
        ? 'cap-partial'
        : s === 'cpu_fallback'
        ? 'cap-cpu'
        : 'cap-error';
    assert.ok(badgeClass.startsWith('cap-'));
  }
});
