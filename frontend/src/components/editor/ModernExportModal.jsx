import React, { useState, useEffect, useRef } from 'react';
import {
  startEditorRender,
  fetchEditorRenderStatus,
  fetchEditorRenders,
  cancelEditorRender,
  retryEditorRender,
  getEditorRenderDownloadUrl,
} from '../../lib/api';

export default function ModernExportModal({
  project,
  isOpen,
  onClose,
  onSaveProject,
}) {
  const [resolution, setResolution] = useState('match_project');
  const [fps, setFps] = useState('30');
  const [encoder, setEncoder] = useState('auto');
  const [quality, setQuality] = useState('high');
  const [burnCaptions, setBurnCaptions] = useState(true);

  const [activeRender, setActiveRender] = useState(null);
  const [renderHistory, setRenderHistory] = useState([]);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [error, setError] = useState(null);

  const pollIntervalRef = useRef(null);

  // Load existing renders on open
  useEffect(() => {
    if (!isOpen || !project?.project_id) return;

    fetchEditorRenders(project.project_id)
      .then((list) => {
        setRenderHistory(list || []);
        const running = (list || []).find((r) =>
          ['queued', 'validating', 'rendering', 'finalizing'].includes(r.status)
        );
        if (running) {
          setActiveRender(running);
        } else if (list && list.length > 0 && !activeRender) {
          setActiveRender(list[0]);
        }
      })
      .catch(() => {});
  }, [isOpen, project?.project_id]);

  // Polling for active render status
  useEffect(() => {
    if (!activeRender || !['queued', 'validating', 'rendering', 'finalizing'].includes(activeRender.status)) {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
      }
      return;
    }

    pollIntervalRef.current = setInterval(async () => {
      try {
        const updated = await fetchEditorRenderStatus(project.project_id, activeRender.render_id);
        setActiveRender(updated);
        if (['completed', 'failed', 'cancelled'].includes(updated.status)) {
          const list = await fetchEditorRenders(project.project_id);
          setRenderHistory(list || []);
        }
      } catch (err) {
        console.warn('Render polling error:', err);
      }
    }, 1500);

    return () => {
      if (pollIntervalRef.current) {
        clearInterval(pollIntervalRef.current);
        pollIntervalRef.current = null;
      }
    };
  }, [activeRender?.render_id, activeRender?.status, project?.project_id]);

  if (!isOpen || !project) return null;

  // Compute timeline statistics
  let timelineDuration = 0;
  [...(project.clips || []), ...(project.text_elements || [])].forEach((item) => {
    const end = (Number(item.timeline_start) || 0) + (Number(item.duration) || 0);
    if (end > timelineDuration) timelineDuration = end;
  });

  const handleStartRender = async () => {
    setSubmitting(true);
    setError(null);

    try {
      let currentVersion = project.version || 1;
      if (onSaveProject) {
        const savedProj = await onSaveProject();
        if (savedProj?.version) {
          currentVersion = savedProj.version;
        }
      }

      let targetW = project.width || 1080;
      let targetH = project.height || 1920;
      if (resolution === '1080x1920') {
        targetW = 1080;
        targetH = 1920;
      } else if (resolution === '1920x1080') {
        targetW = 1920;
        targetH = 1080;
      } else if (resolution === '720x1280') {
        targetW = 720;
        targetH = 1280;
      }

      const payload = {
        expected_version: currentVersion,
        resolution: resolution === 'match_project' ? `${targetW}x${targetH}` : resolution,
        fps: parseInt(fps, 10) || 30,
        encoder_preference: encoder,
        quality_preset: quality,
        burn_captions: burnCaptions,
      };

      const result = await startEditorRender(project.project_id, payload);
      setActiveRender(result);

      const list = await fetchEditorRenders(project.project_id);
      setRenderHistory(list || []);
    } catch (err) {
      setError(err.message || 'Failed to start export render.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancelRender = async (renderId) => {
    setCancelling(true);
    try {
      await cancelEditorRender(project.project_id, renderId);
      const updated = await fetchEditorRenderStatus(project.project_id, renderId);
      setActiveRender(updated);
    } catch (err) {
      alert(`Cancel error: ${err.message}`);
    } finally {
      setCancelling(false);
    }
  };

  const handleRetryRender = async (renderId) => {
    setRetrying(true);
    try {
      const resp = await retryEditorRender(project.project_id, renderId);
      setActiveRender(resp);
    } catch (err) {
      alert(`Retry error: ${err.message}`);
    } finally {
      setRetrying(false);
    }
  };

  const isRendering = activeRender && ['queued', 'validating', 'rendering', 'finalizing'].includes(activeRender.status);

  return (
    <div
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        bottom: 0,
        backgroundColor: 'rgba(0,0,0,0.75)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
      }}
    >
      <div
        style={{
          backgroundColor: 'var(--ed-bg-surface)',
          border: '1px solid var(--ed-border)',
          borderRadius: 'var(--ed-radius-lg)',
          width: '520px',
          maxHeight: '90vh',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          boxShadow: '0 20px 40px rgba(0,0,0,0.8)',
        }}
      >
        {/* Header */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px 20px',
            borderBottom: '1px solid var(--ed-border)',
          }}
        >
          <div style={{ fontSize: '16px', fontWeight: 700 }}>Render & Export Video</div>
          <button className="ed-btn ed-btn-ghost" onClick={onClose} style={{ padding: '4px 8px' }}>
            ✕
          </button>
        </div>

        {/* Content */}
        <div style={{ padding: '20px', overflowY: 'auto' }}>
          {error && (
            <div
              style={{
                color: 'var(--ed-rose)',
                fontSize: '12px',
                marginBottom: '16px',
                padding: '10px',
                backgroundColor: 'rgba(244, 63, 94, 0.1)',
                borderRadius: 'var(--ed-radius-md)',
              }}
            >
              {error}
            </div>
          )}

          {/* Stats Summary */}
          <div
            style={{
              display: 'flex',
              gap: '12px',
              backgroundColor: 'var(--ed-bg-panel)',
              padding: '12px',
              borderRadius: 'var(--ed-radius-md)',
              marginBottom: '16px',
            }}
          >
            <div>
              <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>TIMELINE DURATION</div>
              <div style={{ fontSize: '14px', fontWeight: 600, color: 'var(--ed-cyan)' }}>
                {timelineDuration.toFixed(1)}s
              </div>
            </div>
            <div>
              <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>CLIPS</div>
              <div style={{ fontSize: '14px', fontWeight: 600 }}>{(project.clips || []).length}</div>
            </div>
            <div>
              <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>CAPTIONS</div>
              <div style={{ fontSize: '14px', fontWeight: 600 }}>{(project.text_elements || []).length}</div>
            </div>
            <div>
              <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>ASPECT RATIO</div>
              <div style={{ fontSize: '14px', fontWeight: 600 }}>{project.aspect_ratio || '9:16'}</div>
            </div>
          </div>

          {/* Export Settings */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '16px' }}>
            <div>
              <label style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', display: 'block', marginBottom: '4px' }}>
                Resolution
              </label>
              <select
                className="ed-select"
                style={{ width: '100%' }}
                value={resolution}
                onChange={(e) => setResolution(e.target.value)}
                disabled={isRendering}
              >
                <option value="match_project">Match Project ({project.width}x{project.height})</option>
                <option value="1080x1920">1080x1920 (Full HD 9:16)</option>
                <option value="720x1280">720x1280 (HD 9:16)</option>
                <option value="1920x1080">1920x1080 (Full HD 16:9)</option>
              </select>
            </div>

            <div>
              <label style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', display: 'block', marginBottom: '4px' }}>
                Frame Rate
              </label>
              <select
                className="ed-select"
                style={{ width: '100%' }}
                value={fps}
                onChange={(e) => setFps(e.target.value)}
                disabled={isRendering}
              >
                <option value="30">30 FPS (Standard)</option>
                <option value="60">60 FPS (Smooth)</option>
                <option value="24">24 FPS (Cinematic)</option>
              </select>
            </div>

            <div>
              <label style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', display: 'block', marginBottom: '4px' }}>
                Hardware Acceleration
              </label>
              <select
                className="ed-select"
                style={{ width: '100%' }}
                value={encoder}
                onChange={(e) => setEncoder(e.target.value)}
                disabled={isRendering}
              >
                <option value="auto">Auto (NVENC with CPU Fallback)</option>
                <option value="nvenc">Force NVIDIA NVENC (Fastest)</option>
                <option value="cpu">Force CPU libx264 (Compatible)</option>
              </select>
            </div>

            <div>
              <label style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', display: 'block', marginBottom: '4px' }}>
                Quality Preset
              </label>
              <select
                className="ed-select"
                style={{ width: '100%' }}
                value={quality}
                onChange={(e) => setQuality(e.target.value)}
                disabled={isRendering}
              >
                <option value="high">High Quality (CRF 18)</option>
                <option value="medium">Medium Quality (CRF 23)</option>
                <option value="low">Low Quality (Smallest Size)</option>
              </select>
            </div>
          </div>

          <div style={{ marginBottom: '16px' }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px' }}>
              <input
                type="checkbox"
                checked={burnCaptions}
                onChange={(e) => setBurnCaptions(e.target.checked)}
                disabled={isRendering}
              />
              Burn stylized captions directly into exported video stream
            </label>
          </div>

          {/* Active Render Status Card */}
          {activeRender && (
            <div
              style={{
                backgroundColor: 'var(--ed-bg-panel)',
                border: '1px solid var(--ed-border)',
                borderRadius: 'var(--ed-radius-md)',
                padding: '14px',
                marginBottom: '16px',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: '12px', fontWeight: 600 }}>
                  Render Job: {activeRender.render_id}
                </span>
                <span
                  style={{
                    fontSize: '11px',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    color:
                      activeRender.status === 'completed'
                        ? 'var(--ed-emerald)'
                        : activeRender.status === 'failed'
                        ? 'var(--ed-rose)'
                        : 'var(--ed-cyan)',
                  }}
                >
                  {activeRender.status}
                </span>
              </div>

              {/* Progress bar */}
              {isRendering && (
                <div style={{ marginTop: '10px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: 'var(--ed-text-secondary)' }}>
                    <span>{activeRender.stage || 'Rendering...'}</span>
                    <span>{Math.round(activeRender.progress_percent || 0)}%</span>
                  </div>
                  <div style={{ height: '6px', backgroundColor: 'var(--ed-border)', borderRadius: '3px', overflow: 'hidden', marginTop: '4px' }}>
                    <div
                      style={{
                        width: `${activeRender.progress_percent || 0}%`,
                        height: '100%',
                        backgroundColor: 'var(--ed-accent)',
                        transition: 'width 0.3s ease',
                      }}
                    />
                  </div>
                </div>
              )}

              {/* Error details */}
              {activeRender.status === 'failed' && (
                <div style={{ color: 'var(--ed-rose)', fontSize: '11px', marginTop: '8px' }}>
                  {activeRender.error_message || 'Video composition failed.'}
                </div>
              )}

              {/* Action buttons */}
              <div style={{ display: 'flex', gap: '8px', marginTop: '12px' }}>
                {activeRender.status === 'completed' && (
                  <a
                    href={getEditorRenderDownloadUrl(project.project_id, activeRender.render_id)}
                    download
                    className="ed-btn ed-btn-primary"
                    style={{ textDecoration: 'none', fontSize: '12px', padding: '6px 12px' }}
                  >
                    ⬇ Download MP4 Video
                  </a>
                )}

                {isRendering && (
                  <button
                    className="ed-btn ed-btn-ghost"
                    style={{ color: 'var(--ed-rose)', fontSize: '11px' }}
                    disabled={cancelling}
                    onClick={() => handleCancelRender(activeRender.render_id)}
                  >
                    {cancelling ? 'Cancelling...' : 'Cancel Render'}
                  </button>
                )}

                {activeRender.status === 'failed' && (
                  <button
                    className="ed-btn ed-btn-ghost"
                    style={{ fontSize: '11px' }}
                    disabled={retrying}
                    onClick={() => handleRetryRender(activeRender.render_id)}
                  >
                    {retrying ? 'Retrying...' : '🔄 Retry Render'}
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div
          style={{
            padding: '14px 20px',
            borderTop: '1px solid var(--ed-border)',
            display: 'flex',
            justifyContent: 'flex-end',
            gap: '10px',
            backgroundColor: 'var(--ed-bg-panel)',
          }}
        >
          <button className="ed-btn ed-btn-ghost" onClick={onClose}>
            Close
          </button>
          <button
            className="ed-btn ed-btn-primary"
            disabled={submitting || isRendering}
            onClick={handleStartRender}
          >
            {submitting ? 'Starting...' : isRendering ? 'Export in Progress...' : 'Start Export'}
          </button>
        </div>
      </div>
    </div>
  );
}
