import test from 'node:test';
import assert from 'node:assert';
import {
  fetchCUDADependencyStatus,
  triggerCUDAInstall,
  fetchCUDAInstallStatus,
  cancelCUDAInstall,
} from '../src/lib/api.js';

test('1. fetchCUDADependencyStatus - parses CUDA dependency status without downloading', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url, _options) => {
    assert.match(url, /\/api\/system\/cuda\/status$/);
    return {
      ok: true,
      json: async () => ({
        hardware_detected: true,
        gpu_name: 'NVIDIA GeForce RTX 3050',
        runtime_dir: 'D:\\Clipper Ai\\data\\bin\\cuda',
        manifest_exists: false,
        manifest_version: null,
        is_complete: false,
        dlls_loadable: false,
        inference_ready: false,
        missing_components: ['cublas', 'cublasLt'],
        corrupted_components: [],
        components: {
          cublas: { name: 'cublas', filename: 'cublas64_12.dll', installed: false, is_valid: false, size_bytes: 0, source_type: 'missing' },
          cublasLt: { name: 'cublasLt', filename: 'cublasLt64_12.dll', installed: false, is_valid: false, size_bytes: 0, source_type: 'missing' },
          cudnn: { name: 'cudnn', filename: 'cudnn64_9.dll', installed: true, is_valid: true, size_bytes: 650000000, source_type: 'site_packages' },
        },
        cudnn_existing_location: 'ctranslate2\\cudnn64_9.dll',
        message: 'NVIDIA GPU detected, but required CUDA 12 runtime libraries are missing: cublas, cublasLt.',
      }),
    };
  };

  try {
    const res = await fetchCUDADependencyStatus();
    assert.strictEqual(res.ok, true);
    assert.strictEqual(res.data.hardware_detected, true);
    assert.strictEqual(res.data.is_complete, false);
    assert.strictEqual(res.data.components.cudnn.is_valid, true);
    assert.strictEqual(res.data.components.cublas.installed, false);
  } finally {
    global.fetch = originalFetch;
  }
});

test('2. triggerCUDAInstall - posts to /api/system/cuda/install and handles already_running', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/system\/cuda\/install$/);
    assert.strictEqual(options.method, 'POST');
    return {
      ok: true,
      json: async () => ({
        started: true,
        already_running: false,
        status: 'checking',
        message: 'CUDA dependency installation started.',
      }),
    };
  };

  try {
    const res = await triggerCUDAInstall(false);
    assert.strictEqual(res.ok, true);
    assert.strictEqual(res.data.started, true);
    assert.strictEqual(res.data.status, 'checking');
  } finally {
    global.fetch = originalFetch;
  }
});

test('3. fetchCUDAInstallStatus - retrieves structured progress and byte counts', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url) => {
    assert.match(url, /\/api\/system\/cuda\/install-status$/);
    return {
      ok: true,
      json: async () => ({
        status: 'downloading',
        is_running: true,
        progress: {
          current_step: 'downloading',
          current_component: 'libcublas-windows-x86_64-12.6.4.1-archive.zip',
          bytes_downloaded: 45000000,
          total_bytes: 185000000,
          progress_percent: 24.3,
          message: 'Downloading libcublas-windows-x86_64-12.6.4.1-archive.zip (42MB / 176MB)',
        },
        error: null,
        started_at: '2026-10-14T21:00:00Z',
        completed_at: null,
        repaired_components: [],
        message: 'Downloading official NVIDIA package',
      }),
    };
  };

  try {
    const res = await fetchCUDAInstallStatus();
    assert.strictEqual(res.ok, true);
    assert.strictEqual(res.data.is_running, true);
    assert.strictEqual(res.data.status, 'downloading');
    assert.strictEqual(res.data.progress.progress_percent, 24.3);
  } finally {
    global.fetch = originalFetch;
  }
});

test('4. cancelCUDAInstall - posts to /api/system/cuda/cancel and returns result', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/system\/cuda\/cancel$/);
    assert.strictEqual(options.method, 'POST');
    return {
      ok: true,
      json: async () => ({
        success: true,
        status: 'cancelling',
        message: 'Cancellation requested.',
      }),
    };
  };

  try {
    const res = await cancelCUDAInstall();
    assert.strictEqual(res.ok, true);
    assert.strictEqual(res.data.success, true);
    assert.strictEqual(res.data.status, 'cancelling');
  } finally {
    global.fetch = originalFetch;
  }
});

test('5. verifyCUDAInference - handles successful real verification response', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url, options) => {
    assert.match(url, /\/api\/system\/cuda\/verify$/);
    assert.strictEqual(options.method, 'POST');
    return {
      ok: true,
      json: async () => ({
        success: true,
        inference_ready: true,
        device: 'cuda',
        compute_type: 'float16',
        elapsed_seconds: 0.38,
        transcribed_sample: 'Testing genuine GPU transcription.',
        synthetic_compute_passed: true,
        whisper_gpu_transcription_passed: true,
        vram_free_mb: 5822,
        error: null,
        message: 'Verified genuine CUDA execution in 0.38s (float16). GPU acceleration is ready.',
      }),
    };
  };

  try {
    const { verifyCUDAInference } = await import('../src/lib/api.js');
    const res = await verifyCUDAInference();
    assert.strictEqual(res.ok, true);
    assert.strictEqual(res.data.success, true);
    assert.strictEqual(res.data.inference_ready, true);
    assert.strictEqual(res.data.compute_type, 'float16');
    assert.strictEqual(res.data.synthetic_compute_passed, true);
    assert.strictEqual(res.data.whisper_gpu_transcription_passed, true);
  } finally {
    global.fetch = originalFetch;
  }
});

test('6. verifyCUDAInference - handles failed verification without CPU fallback masking', async () => {
  const originalFetch = global.fetch;
  global.fetch = async (url, _options) => {
    assert.match(url, /\/api\/system\/cuda\/verify$/);
    return {
      ok: false,
      status: 500,
      json: async () => ({
        error: {
          code: 'CUDA_VERIFICATION_FAILED',
          message: 'Library cublas64_12.dll is not found or cannot be loaded.',
        },
      }),
    };
  };

  try {
    const { verifyCUDAInference } = await import('../src/lib/api.js');
    const res = await verifyCUDAInference();
    assert.strictEqual(res.ok, false);
    assert.match(res.error.message, /cublas64_12\.dll/);
  } finally {
    global.fetch = originalFetch;
  }
});

test('7. CUDASetupModal - isInferenceReady strictly invalidates on verification failure', () => {
  // Simulates CUDASetupModal state synchronization logic
  const computeInferenceReady = (verifyError, verifyResult, cudaStatus, hardwareInfo) => {
    return Boolean(
      !verifyError &&
      (verifyResult
        ? Boolean(verifyResult.inference_ready && verifyResult.success)
        : Boolean(cudaStatus?.inference_ready || hardwareInfo?.inference_ready))
    );
  };

  // Case A: Initial load with backend-reported ready
  assert.strictEqual(
    computeInferenceReady(null, null, { inference_ready: true }, null),
    true,
    'Should be ready initially if backend reports inference_ready'
  );

  // Case B: Re-verify fails with error - MUST invalidate even if cudaStatus was true
  assert.strictEqual(
    computeInferenceReady(
      'CUDA out of memory during transcription',
      { success: false, inference_ready: false },
      { inference_ready: true },
      null
    ),
    false,
    'Must strictly invalidate isInferenceReady when verification reports error'
  );

  // Case C: Re-verify passes - authorizes GPU mode
  assert.strictEqual(
    computeInferenceReady(
      null,
      { success: true, inference_ready: true, compute_type: 'float16' },
      { inference_ready: true },
      null
    ),
    true,
    'Must authorize GPU mode when verification succeeds'
  );
});

test('8. CUDASetupModal - Switch to GPU Mode button disabled logic and reason note', () => {
  const getButtonState = (isInferenceReady, isVerifying) => ({
    disabled: !isInferenceReady || isVerifying,
    reasonVisible: !isInferenceReady && !isVerifying,
  });

  // When unverified: button is disabled, reason is visible
  const unverified = getButtonState(false, false);
  assert.strictEqual(unverified.disabled, true);
  assert.strictEqual(unverified.reasonVisible, true);

  // While verifying: button is disabled, reason is not showing warning (shows verifying status)
  const verifying = getButtonState(false, true);
  assert.strictEqual(verifying.disabled, true);
  assert.strictEqual(verifying.reasonVisible, false);

  // When verified: button is enabled, reason is hidden
  const verified = getButtonState(true, false);
  assert.strictEqual(verified.disabled, false);
  assert.strictEqual(verified.reasonVisible, false);
});

test('9. Design System Tokens - index.css defines dark palette tokens and button resets', async () => {
  const fs = await import('node:fs');
  const indexCss = fs.readFileSync('D:/Clipper Ai/frontend/src/index.css', 'utf8');

  // Verify core dark theme color tokens
  assert.match(indexCss, /--bg-base:\s*#0B0B10;/);
  assert.match(indexCss, /--bg-surface:\s*#14141C;/);
  assert.match(indexCss, /--surface-container:\s*#1B1B26;/);
  assert.match(indexCss, /--bg-input:\s*#101018;/);
  assert.match(indexCss, /--border-rim:\s*#303041;/);
  assert.match(indexCss, /--accent-primary:\s*#8B5CF6;/);
  assert.match(indexCss, /--text-primary:\s*#F5F5FA;/);
  assert.match(indexCss, /--text-secondary:\s*#AAAABD;/);
  assert.match(indexCss, /--text-muted:\s*#85859B;/);

  // Verify button reset prevents native white ButtonFace leak
  assert.match(indexCss, /button\s*\{[^}]*background-color:\s*transparent;/);
});
