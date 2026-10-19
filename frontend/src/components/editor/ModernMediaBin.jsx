import React, { useRef, useState } from 'react';
import { uploadEditorMedia, importAIClipToEditor } from '../../lib/api';

export default function ModernMediaBin({
  project,
  onAddAssetToTimeline,
  onMediaPoolUpdated,
  jobs = [],
}) {
  const fileInputRef = useRef(null);
  const [activeTab, setActiveTab] = useState('media'); // 'media' | 'ai_clips'
  const [isUploading, setIsUploading] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);
  const [uploadError, setUploadError] = useState(null);
  const [importingAiClip, setImportingAiClip] = useState(false);

  // File upload handler
  const handleFileSelected = async (e) => {
    if (isUploading) return;
    const file = e.target.files?.[0];
    if (!file) return;

    setUploadError(null);
    if (file.size === 0) {
      setUploadError('Selected file is empty (0 bytes). Please choose a valid video.');
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    const validExtensions = ['.mp4', '.mov', '.webm', '.mkv', '.avi', '.m4v'];
    const hasValidExt = validExtensions.some((ext) => file.name.toLowerCase().endsWith(ext));
    const isVideoMime = file.type && file.type.startsWith('video/');
    if (!hasValidExt && !isVideoMime) {
      setUploadError('Unsupported file type. Please select a video (.mp4, .mov, .webm, .mkv).');
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    setIsUploading(true);
    setUploadPercent(0);

    try {
      const resp = await uploadEditorMedia({
        file,
        projectId: project?.project_id,
        onProgress: (pct) => setUploadPercent(pct),
      });

      if (resp?.project && onMediaPoolUpdated) {
        onMediaPoolUpdated(resp.project.media_pool, resp.project.clips, resp.project.version);
        if ((!resp.project.clips || resp.project.clips.length === 0) && resp.media_asset && onAddAssetToTimeline) {
          onAddAssetToTimeline(resp.media_asset);
        }
      } else if (resp?.media_asset && onMediaPoolUpdated) {
        const pool = [...(project?.media_pool || []), resp.media_asset];
        onMediaPoolUpdated(pool);
        if ((!project?.clips || project.clips.length === 0) && onAddAssetToTimeline) {
          onAddAssetToTimeline(resp.media_asset);
        }
      }
    } catch (err) {
      const msg = err.message || 'Failed to upload video asset.';
      const action = err.action ? ` ${err.action}` : '';
      setUploadError(`${msg}${action}`);
    } finally {
      setIsUploading(false);
      setUploadPercent(0);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  // AI Clip import handler
  const handleImportClip = async (jobId, clipId) => {
    if (importingAiClip) return;
    setImportingAiClip(true);
    try {
      const resp = await importAIClipToEditor({
        jobId,
        clipId,
        projectId: project?.project_id,
        addToTimeline: true,
      });
      if (resp?.project && onMediaPoolUpdated) {
        onMediaPoolUpdated(resp.project.media_pool, resp.project.clips, resp.project.version);
      }
    } catch (err) {
      alert(`Could not import AI clip: ${err.message}`);
    } finally {
      setImportingAiClip(false);
    }
  };

  const formatDuration = (secs) => {
    const s = Math.max(0, Number(secs) || 0);
    const m = Math.floor(s / 60);
    const sec = Math.floor(s % 60);
    return `${m}:${String(sec).padStart(2, '0')}`;
  };

  const mediaPool = project?.media_pool || [];

  // Extract all candidate clips from passed jobs
  const allJobCandidates = [];
  for (const j of jobs) {
    const cands = j.candidate_summary?.candidates || [];
    for (const c of cands) {
      allJobCandidates.push({
        ...c,
        job_id: j.job_id,
        job_filename: j.original_filename,
      });
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Tab bar */}
      <div className="modern-editor-tabs-bar">
        <button
          className={`modern-editor-tab-btn ${activeTab === 'media' ? 'active' : ''}`}
          onClick={() => setActiveTab('media')}
        >
          Project Media ({mediaPool.length})
        </button>
        <button
          className={`modern-editor-tab-btn ${activeTab === 'ai_clips' ? 'active' : ''}`}
          onClick={() => setActiveTab('ai_clips')}
        >
          AI Clips ({allJobCandidates.length})
        </button>
      </div>

      <div className="modern-editor-sidebar-content">
        {activeTab === 'media' && (
          <div>
            {/* Upload Dropzone */}
            <div
              style={{
                border: '1.5px dashed var(--ed-border)',
                borderRadius: 'var(--ed-radius-md)',
                padding: '16px',
                textAlign: 'center',
                backgroundColor: 'var(--ed-bg-panel)',
                cursor: 'pointer',
                marginBottom: '16px',
                transition: 'border-color 0.15s ease',
              }}
              onClick={() => fileInputRef.current?.click()}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="video/*,.mp4,.mov,.webm,.mkv,.avi,.m4v"
                style={{ display: 'none' }}
                onChange={handleFileSelected}
              />
              <div style={{ fontSize: '24px', marginBottom: '4px' }}>📥</div>
              <div style={{ fontSize: '12px', fontWeight: 600 }}>Import Media Asset</div>
              <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)', marginTop: '2px' }}>
                MP4, MOV, WebM, MKV
              </div>

              {isUploading && (
                <div style={{ marginTop: '10px' }}>
                  <div style={{ fontSize: '11px', color: 'var(--ed-cyan)', marginBottom: '4px' }}>
                    Uploading... {uploadPercent}%
                  </div>
                  <div style={{ height: '4px', backgroundColor: 'var(--ed-border)', borderRadius: '2px', overflow: 'hidden' }}>
                    <div style={{ width: `${uploadPercent}%`, height: '100%', backgroundColor: 'var(--ed-cyan)', transition: 'width 0.2s' }} />
                  </div>
                </div>
              )}
            </div>

            {uploadError && (
              <div style={{ color: 'var(--ed-rose)', fontSize: '11px', marginBottom: '12px', padding: '6px', backgroundColor: 'rgba(244, 63, 94, 0.1)', borderRadius: '4px' }}>
                {uploadError}
              </div>
            )}

            {/* Media Asset Grid */}
            <div className="media-bin-grid">
              {mediaPool.map((asset) => (
                <div key={asset.source_id} className="media-asset-card">
                  <div className="media-asset-thumb">
                    🎬
                  </div>
                  <div className="media-asset-name" title={asset.name}>
                    {asset.name}
                  </div>
                  <div className="media-asset-meta">
                    {formatDuration(asset.duration_seconds)} • {asset.width}x{asset.height}
                  </div>
                  <button
                    className="ed-btn ed-btn-ghost"
                    style={{ marginTop: '6px', padding: '3px 6px', fontSize: '10px', width: '100%' }}
                    onClick={() => onAddAssetToTimeline?.(asset)}
                  >
                    + Add to Timeline
                  </button>
                </div>
              ))}
            </div>

            {mediaPool.length === 0 && !isUploading && (
              <div style={{ textAlign: 'center', color: 'var(--ed-text-muted)', fontSize: '11px', marginTop: '20px' }}>
                No video assets in project yet.
              </div>
            )}
          </div>
        )}

        {activeTab === 'ai_clips' && (
          <div>
            <div style={{ fontSize: '11px', color: 'var(--ed-text-muted)', marginBottom: '12px' }}>
              Import viral clips directly from your active AI clipping session:
            </div>

            {allJobCandidates.map((c) => (
              <div
                key={`${c.job_id}_${c.candidate_id}`}
                style={{
                  background: 'var(--ed-bg-panel)',
                  border: '1px solid var(--ed-border)',
                  borderRadius: 'var(--ed-radius-md)',
                  padding: '10px',
                  marginBottom: '10px',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--ed-text-primary)' }}>
                    Clip #{c.candidate_id}
                  </span>
                  <span style={{ fontSize: '10px', color: 'var(--ed-cyan)', fontWeight: 600 }}>
                    Score: {Math.round((c.score || 0) * 100)}%
                  </span>
                </div>

                <div style={{ fontSize: '11px', color: 'var(--ed-text-secondary)', marginTop: '4px', fontStyle: 'italic' }}>
                  "{c.headline || c.opening_hook || 'High energy speech segment'}"
                </div>

                <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)', marginTop: '4px' }}>
                  Duration: {Number(c.duration || 0).toFixed(1)}s • Source: {c.job_filename || c.job_id}
                </div>

                <button
                  className="ed-btn ed-btn-primary"
                  style={{ marginTop: '8px', width: '100%', fontSize: '11px', padding: '4px 8px' }}
                  disabled={importingAiClip}
                  onClick={() => handleImportClip(c.job_id, c.candidate_id)}
                >
                  {importingAiClip ? 'Importing...' : '+ Import to Timeline'}
                </button>
              </div>
            ))}

            {allJobCandidates.length === 0 && (
              <div style={{ textAlign: 'center', color: 'var(--ed-text-muted)', fontSize: '11px', marginTop: '30px' }}>
                No active AI clipping jobs found. Generate candidates on the Home tab first.
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
