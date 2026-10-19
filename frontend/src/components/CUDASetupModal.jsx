import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  fetchCUDADependencyStatus,
  triggerCUDAInstall,
  fetchCUDAInstallStatus,
  cancelCUDAInstall,
  verifyCUDAInference,
} from '../lib/api';

export default function CUDASetupModal({
  isOpen,
  onClose,
  hardwareInfo,
  onSetupSuccess,
  onActivateGPU,
}) {
  const [cudaStatus, setCudaStatus] = useState(null);
  const [installStatus, setInstallStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState(false);
  const [userError, setUserError] = useState(null);

  // Verification state
  const [isVerifying, setIsVerifying] = useState(false);
  const [verifyStage, setVerifyStage] = useState(null); // 1 to 5
  const [verifyResult, setVerifyResult] = useState(null);
  const [verifyError, setVerifyError] = useState(null);

  const pollTimerRef = useRef(null);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      const [depRes, instRes] = await Promise.all([
        fetchCUDADependencyStatus(),
        fetchCUDAInstallStatus(),
      ]);

      if (depRes.ok) setCudaStatus(depRes.data);
      if (instRes.ok) setInstallStatus(instRes.data);
      setUserError(null);
      return instRes?.data;
    } catch (err) {
      setUserError(err.message || 'Unable to communicate with backend.');
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  const pollInstallStatus = useCallback(async () => {
    try {
      const res = await fetchCUDAInstallStatus();
      if (res.ok) {
        setInstallStatus(res.data);
        if (!res.data.is_running) {
          stopPolling();
          // Refresh dependency audit
          const depRes = await fetchCUDADependencyStatus();
          if (depRes.ok) setCudaStatus(depRes.data);
          if (res.data.status === 'completed' && onSetupSuccess) {
            onSetupSuccess();
          }
        }
      }
    } catch (err) {
      console.warn('Poll error:', err);
    }
  }, [stopPolling, onSetupSuccess]);

  const startPolling = useCallback(() => {
    stopPolling();
    pollTimerRef.current = setInterval(pollInstallStatus, 1000);
  }, [pollInstallStatus, stopPolling]);

  // Keyboard Escape listener
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape' && !installStatus?.is_running && !isVerifying) {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, installStatus?.is_running, isVerifying, onClose]);

  useEffect(() => {
    if (isOpen) {
      setLoading(true);
      loadStatus().then((currentInst) => {
        if (currentInst?.is_running) {
          startPolling();
        }
      });
    } else {
      stopPolling();
      setIsVerifying(false);
      setVerifyStage(null);
      setVerifyError(null);
    }
    return () => stopPolling();
  }, [isOpen, loadStatus, startPolling, stopPolling]);

  const handleStartInstall = async (force = false) => {
    setActionLoading(true);
    setUserError(null);
    try {
      const res = await triggerCUDAInstall(force);
      if (res.ok) {
        await pollInstallStatus();
        startPolling();
      } else {
        setUserError(res.error?.message || 'Failed to start CUDA installation.');
      }
    } catch (err) {
      setUserError(err.message || 'Error triggering setup.');
    } finally {
      setActionLoading(false);
    }
  };

  const handleCancelInstall = async () => {
    setActionLoading(true);
    try {
      const res = await cancelCUDAInstall();
      if (res.ok) {
        await pollInstallStatus();
      } else {
        setUserError(res.error?.message || 'Failed to cancel installation.');
      }
    } catch (err) {
      setUserError(err.message || 'Error requesting cancellation.');
    } finally {
      setActionLoading(false);
    }
  };

  const handleVerifyInference = async () => {
    setIsVerifying(true);
    setVerifyError(null);
    setVerifyResult(null);

    // Progressive stage feedback while async verification executes
    setVerifyStage(1); // Checking runtime & DLLs
    const t1 = setTimeout(() => setVerifyStage(2), 500); // Initializing CUDA & VRAM
    const t2 = setTimeout(() => setVerifyStage(3), 1000); // Testing GPU computation
    const t3 = setTimeout(() => setVerifyStage(4), 1500); // Real Whisper transcription

    try {
      const res = await verifyCUDAInference();
      clearTimeout(t1);
      clearTimeout(t2);
      clearTimeout(t3);

      if (res.ok && res.data?.success) {
        setVerifyStage(5);
        setVerifyResult(res.data);
        const depRes = await fetchCUDADependencyStatus();
        if (depRes.ok) setCudaStatus(depRes.data);
        if (onSetupSuccess) onSetupSuccess();
      } else {
        setVerifyStage(5);
        const errDetail = res.data?.error || res.error?.message || 'GPU inference verification failed.';
        setVerifyError(errDetail);
        setVerifyResult(res.data || null);
      }
    } catch (err) {
      clearTimeout(t1);
      clearTimeout(t2);
      clearTimeout(t3);
      setVerifyStage(5);
      setVerifyError(err.message || 'Failed to communicate with verification endpoint.');
    } finally {
      setIsVerifying(false);
    }
  };

  const handleActivateAndClose = (mode = 'gpu') => {
    if (onActivateGPU) {
      onActivateGPU(mode);
    }
    onClose();
  };

  if (!isOpen) return null;

  const isRunning = installStatus?.is_running;
  const isDependenciesComplete = Boolean(cudaStatus?.is_complete || installStatus?.status === 'completed');
  const progress = installStatus?.progress;
  const progressPercent = progress?.progress_percent;
  const bytesDownloaded = progress?.bytes_downloaded || 0;
  const totalBytes = progress?.total_bytes || 0;

  const formatMB = (bytes) => {
    if (!bytes || bytes <= 0) return '0 MB';
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  const components = cudaStatus?.components || {};
  const cublasComp = components.cublas;
  const cublasLtComp = components.cublasLt;
  const cudnnComp = components.cudnn;

  // Strict state synchronization: inference is ONLY ready if not in error and verified
  const isInferenceReady = Boolean(
    !verifyError &&
    (verifyResult
      ? Boolean(verifyResult.inference_ready && verifyResult.success)
      : Boolean(cudaStatus?.inference_ready || hardwareInfo?.inference_ready))
  );

  const gpuDisplayName = hardwareInfo?.gpu_name || cudaStatus?.gpu_name || 'NVIDIA GPU';

  return (
    <div className="modal-overlay-custom" role="dialog" aria-modal="true" aria-labelledby="cuda-setup-title-id">
      <div className="modal-card-custom cuda-setup-card">
        {/* Header */}
        <header className="cuda-setup-header">
          <div className="cuda-header-left">
            <span className="material-symbols-outlined cuda-gpu-icon" aria-hidden="true">memory</span>
            <div>
              <h3 id="cuda-setup-title-id" className="cuda-setup-title">NVIDIA CUDA 12 Hardware Setup</h3>
              <p className="cuda-setup-subtitle">
                cuBLAS runtime dependencies & verified CTranslate2 GPU execution
              </p>
            </div>
          </div>
          <button
            type="button"
            className="btn-icon-dismiss"
            onClick={onClose}
            disabled={(isRunning || isVerifying) && !actionLoading}
            title={isRunning ? 'Please wait or cancel installation first' : 'Close setup modal'}
            aria-label="Close setup modal"
          >
            <span className="material-symbols-outlined">close</span>
          </button>
        </header>

        {loading ? (
          <div className="cuda-loading-box">
            <span className="material-symbols-outlined spin" aria-hidden="true">sync</span>
            <span>Auditing local runtime dependencies...</span>
          </div>
        ) : (
          <div className="cuda-setup-content">
            {/* GPU Hardware Card */}
            <div className="cuda-hardware-banner">
              <div className="cuda-banner-info">
                <span className="cuda-banner-label">Detected GPU</span>
                <span className="cuda-banner-val">{gpuDisplayName}</span>
              </div>
              <div className="cuda-banner-badge">
                <span
                  className={`cuda-status-pill ${
                    isInferenceReady
                      ? 'completed'
                      : isDependenciesComplete
                      ? 'verifying'
                      : isRunning
                      ? 'installing'
                      : 'not_installed'
                  }`}
                >
                  {isInferenceReady
                    ? 'CUDA Verified & Ready'
                    : isDependenciesComplete
                    ? 'Installed (Unverified)'
                    : isRunning
                    ? 'Installing...'
                    : 'Setup Required'}
                </span>
              </div>
            </div>

            {/* Runtime Components Checklist */}
            <div className="cuda-components-card">
              <div className="cuda-components-title">Runtime Components</div>
              <div className="cuda-component-row">
                <div className="cuda-comp-meta">
                  <span className="cuda-comp-name">cublas64_12.dll</span>
                  <span className="cuda-comp-desc">NVIDIA cuBLAS 12.6.4 Library (Required)</span>
                </div>
                <span className={`cuda-comp-status ${cublasComp?.is_valid ? 'pass' : 'missing'}`}>
                  {cublasComp?.is_valid ? 'Verified' : 'Missing'}
                </span>
              </div>

              <div className="cuda-component-row">
                <div className="cuda-comp-meta">
                  <span className="cuda-comp-name">cublasLt64_12.dll</span>
                  <span className="cuda-comp-desc">NVIDIA cuBLASLt 12.6.4 Library (Required)</span>
                </div>
                <span className={`cuda-comp-status ${cublasLtComp?.is_valid ? 'pass' : 'missing'}`}>
                  {cublasLtComp?.is_valid ? 'Verified' : 'Missing'}
                </span>
              </div>

              <div className="cuda-component-row">
                <div className="cuda-comp-meta">
                  <span className="cuda-comp-name">cudnn64_9.dll</span>
                  <span className="cuda-comp-desc">NVIDIA cuDNN 9 Library (Bundled with CTranslate2)</span>
                </div>
                <span className={`cuda-comp-status ${cudnnComp?.is_valid ? 'pass' : 'missing'}`}>
                  {cudnnComp?.is_valid ? 'Reused (0 MB)' : 'Missing'}
                </span>
              </div>
            </div>

            {/* Error Banner */}
            {userError && (
              <div className="cuda-error-banner">
                <span className="material-symbols-outlined" aria-hidden="true">error</span>
                <span>{userError}</span>
              </div>
            )}

            {/* Active Installation / Progress Box */}
            {isRunning && (
              <div className="cuda-progress-card">
                <div className="cuda-progress-header">
                  <span className="cuda-progress-step">
                    <span className="material-symbols-outlined spin" style={{ fontSize: '16px' }} aria-hidden="true">
                      sync
                    </span>
                    {progress?.current_step?.toUpperCase() || 'DOWNLOADING'}
                  </span>
                  <span className="cuda-progress-bytes">
                    {totalBytes > 0
                      ? `${formatMB(bytesDownloaded)} / ${formatMB(totalBytes)}`
                      : formatMB(bytesDownloaded)}
                    {progressPercent !== null && progressPercent !== undefined
                      ? ` (${progressPercent}%)`
                      : ''}
                  </span>
                </div>

                <div className="cuda-progress-bar-track">
                  <div
                    className={`cuda-progress-bar-fill ${progressPercent === null ? 'indeterminate' : ''}`}
                    style={{
                      width: progressPercent !== null ? `${Math.min(100, Math.max(0, progressPercent))}%` : '100%',
                    }}
                  />
                </div>

                <div className="cuda-progress-msg">
                  {progress?.message || 'Processing CUDA packages...'}
                </div>
              </div>
            )}

            {/* Verification Stage Box (Active or Results) */}
            {isDependenciesComplete && !isRunning && (
              <div className="cuda-verify-box">
                <div className="cuda-components-title" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span>GPU Inference Verification</span>
                  {isInferenceReady && (
                    <span style={{ color: '#34d399', textTransform: 'none', fontWeight: 600, fontSize: '11px' }}>
                      ✓ Verified on {gpuDisplayName}
                    </span>
                  )}
                </div>

                {/* 5 Distinct Stages */}
                <div className="cuda-verify-stages">
                  {/* Stage 1 */}
                  <div
                    className={`cuda-stage-item ${
                      isVerifying && verifyStage === 1
                        ? 'active'
                        : verifyStage > 1 || isInferenceReady
                        ? 'passed'
                        : ''
                    }`}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                      {isVerifying && verifyStage === 1 ? (
                        <span className="spin" style={{ display: 'inline-block' }}>sync</span>
                      ) : (verifyStage > 1 || isInferenceReady) ? (
                        'check_circle'
                      ) : (
                        'circle'
                      )}
                    </span>
                    <span>1. Checking runtime files & DLL directory registration</span>
                  </div>

                  {/* Stage 2 */}
                  <div
                    className={`cuda-stage-item ${
                      isVerifying && verifyStage === 2
                        ? 'active'
                        : verifyStage > 2 || isInferenceReady
                        ? 'passed'
                        : ''
                    }`}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                      {isVerifying && verifyStage === 2 ? (
                        <span className="spin" style={{ display: 'inline-block' }}>sync</span>
                      ) : (verifyStage > 2 || isInferenceReady) ? (
                        'check_circle'
                      ) : (
                        'circle'
                      )}
                    </span>
                    <span>2. Initializing CUDA context & checking free VRAM</span>
                  </div>

                  {/* Stage 3 */}
                  <div
                    className={`cuda-stage-item ${
                      isVerifying && verifyStage === 3
                        ? 'active'
                        : verifyStage > 3 || isInferenceReady
                        ? 'passed'
                        : ''
                    }`}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                      {isVerifying && verifyStage === 3 ? (
                        <span className="spin" style={{ display: 'inline-block' }}>sync</span>
                      ) : (verifyStage > 3 || isInferenceReady) ? (
                        'check_circle'
                      ) : (
                        'circle'
                      )}
                    </span>
                    <span>3. Testing CTranslate2 synthetic GPU computation (float16)</span>
                  </div>

                  {/* Stage 4 */}
                  <div
                    className={`cuda-stage-item ${
                      isVerifying && verifyStage === 4
                        ? 'active'
                        : verifyStage > 4 || isInferenceReady
                        ? 'passed'
                        : ''
                    }`}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                      {isVerifying && verifyStage === 4 ? (
                        <span className="spin" style={{ display: 'inline-block' }}>sync</span>
                      ) : (verifyStage > 4 || isInferenceReady) ? (
                        'check_circle'
                      ) : (
                        'circle'
                      )}
                    </span>
                    <span>4. Testing real faster-whisper GPU transcription</span>
                  </div>

                  {/* Stage 5: Explicit final result & badge */}
                  <div
                    className={`cuda-stage-item ${
                      isVerifying && verifyStage >= 4
                        ? 'active'
                        : verifyError
                        ? 'failed'
                        : (verifyStage === 5 || isInferenceReady)
                        ? 'passed'
                        : ''
                    }`}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                      {isVerifying && verifyStage >= 4 ? (
                        <span className="spin" style={{ display: 'inline-block' }}>sync</span>
                      ) : verifyError ? (
                        'error'
                      ) : (verifyStage === 5 || isInferenceReady) ? (
                        'verified'
                      ) : (
                        'circle'
                      )}
                    </span>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', width: '100%', gap: '8px' }}>
                      <span>
                        {isVerifying && verifyStage >= 4
                          ? '5. Authorizing GPU execution mode...'
                          : verifyError
                          ? '5. Verification failed — GPU acceleration not authorized'
                          : (verifyStage === 5 || isInferenceReady)
                          ? '5. Verification complete — Genuine GPU acceleration authorized'
                          : '5. Verification result & GPU mode authorization'}
                      </span>
                      <span
                        className={`cuda-stage-badge ${
                          isVerifying && verifyStage >= 4
                            ? 'running'
                            : verifyError
                            ? 'failed'
                            : (verifyStage === 5 || isInferenceReady)
                            ? 'passed'
                            : 'pending'
                        }`}
                      >
                        {isVerifying && verifyStage >= 4
                          ? 'VERIFYING'
                          : verifyError
                          ? 'FAILED'
                          : (verifyStage === 5 || isInferenceReady)
                          ? 'PASSED'
                          : 'PENDING'}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Verification Stats on Success */}
                {(verifyResult?.success || isInferenceReady) && (
                  <div className="cuda-verify-stats">
                    <div className="cuda-stat-tile">
                      <span className="cuda-stat-label">Device</span>
                      <span className="cuda-stat-val">CUDA (GPU 0)</span>
                    </div>
                    <div className="cuda-stat-tile">
                      <span className="cuda-stat-label">Compute Type</span>
                      <span className="cuda-stat-val">{verifyResult?.compute_type || 'float16'}</span>
                    </div>
                    <div className="cuda-stat-tile">
                      <span className="cuda-stat-label">Execution Time</span>
                      <span className="cuda-stat-val">
                        {verifyResult?.elapsed_seconds !== undefined ? `${verifyResult.elapsed_seconds}s` : 'Verified'}
                      </span>
                    </div>
                  </div>
                )}

                {/* Transcribed sample note */}
                {verifyResult?.transcribed_sample && (
                  <div style={{ fontSize: '11px', color: 'var(--text-secondary)', background: 'rgba(255,255,255,0.02)', padding: '6px 8px', borderRadius: '4px', border: '1px solid rgba(255,255,255,0.05)' }}>
                    <strong>Transcribed Sample:</strong> &quot;{verifyResult.transcribed_sample}&quot;
                  </div>
                )}

                {/* Verification Failure Message */}
                {verifyError && (
                  <div className="cuda-error-banner" style={{ marginTop: '4px' }}>
                    <span className="material-symbols-outlined">error</span>
                    <div>
                      <strong>Verification Failed:</strong> {verifyError}
                      <p style={{ margin: '3px 0 0', fontSize: '11px', color: 'var(--text-secondary)' }}>
                        Inference remains on multi-core CPU (int8). You can retry verification or continue safely on CPU.
                      </p>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Actions Row */}
            <div className="cuda-actions-row">
              {isRunning ? (
                <button
                  type="button"
                  className="btn-danger-outline"
                  onClick={handleCancelInstall}
                  disabled={actionLoading}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>cancel</span>
                  {actionLoading ? 'Cancelling...' : 'Cancel Setup'}
                </button>
              ) : isDependenciesComplete ? (
                <>
                  <button
                    type="button"
                    className="btn-file-subtle"
                    onClick={handleVerifyInference}
                    disabled={isVerifying}
                    title="Run live GPU verification test"
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                      {isVerifying ? 'sync' : 'refresh'}
                    </span>
                    {isVerifying ? 'Verifying...' : isInferenceReady ? 'Re-verify' : 'Verify GPU Acceleration'}
                  </button>

                  <button
                    type="button"
                    className="btn-file-subtle"
                    onClick={() => handleActivateAndClose('cpu')}
                    disabled={isVerifying}
                    title="Continue using safe multi-core CPU inference"
                  >
                    Stay on CPU
                  </button>

                  <button
                    type="button"
                    className="btn-brand-primary"
                    onClick={() => handleActivateAndClose('gpu')}
                    disabled={!isInferenceReady || isVerifying}
                    title={
                      !isInferenceReady
                        ? 'GPU mode requires passing verification first'
                        : isVerifying
                        ? 'Verification in progress...'
                        : 'Activate NVIDIA GPU acceleration'
                    }
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>rocket_launch</span>
                    Switch to GPU Mode
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn-file-subtle"
                    onClick={onClose}
                    disabled={actionLoading}
                  >
                    Stay on CPU
                  </button>
                  <button
                    type="button"
                    className="btn-brand-primary"
                    onClick={() => handleStartInstall(false)}
                    disabled={actionLoading}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>bolt</span>
                    {actionLoading ? 'Starting...' : 'Set up GPU Acceleration'}
                  </button>
                </>
              )}
            </div>

            {/* Explicit Reason Banner if GPU mode is disabled */}
            {!isInferenceReady && isDependenciesComplete && !isVerifying && (
              <div className="cuda-disabled-reason-note">
                <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>info</span>
                <span>
                  Switch to GPU Mode is disabled until verification succeeds. Click &quot;Verify GPU Acceleration&quot; to test your GPU.
                </span>
              </div>
            )}

            {/* CPU Reassurance Footer */}
            <div className="cuda-footer-note">
              🔒 <strong>CPU Fallback Guarantee:</strong> CPU inference (int8) remains 100% active and dependable on all Windows systems. Verification never falls back silently during testing.
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
