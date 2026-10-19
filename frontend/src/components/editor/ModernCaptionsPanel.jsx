import React, { useState, useRef } from 'react';
import {
  importSRTSubtitles,
  exportSRTSubtitles,
  generateCaptionsFromTranscript,
} from '../../lib/api';

export default function ModernCaptionsPanel({
  project,
  playhead = 0,
  onPlayheadChange,
  selectedTextId,
  onSelectText,
  onAddCaption,
  onUpdateText,
  onDeleteText,
  onDuplicateText,
  onSplitText,
  onMergeText,
  onApplyPresetToAll,
  campaignPresets = {},
  jobs = [],
  onProjectUpdated,
}) {
  const [showImportModal, setShowImportModal] = useState(false);
  const [importText, setImportText] = useState('');
  const [importPreset, setImportPreset] = useState('social_bold');
  const [isImporting, setIsImporting] = useState(false);
  const [importError, setImportError] = useState(null);

  const [isGeneratingAi, setIsGeneratingAi] = useState(false);
  const [aiError, setAiError] = useState(null);

  const fileInputRef = useRef(null);

  const textElements = (project?.text_elements || []).filter(
    (e) => e.element_type === 'caption' || e.element_type === 'subtitle'
  );

  const sortedCaptions = [...textElements].sort(
    (a, b) => (Number(a.timeline_start) || 0) - (Number(b.timeline_start) || 0)
  );

  const formatSeconds = (sec) => {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const remainder = (s % 60).toFixed(2);
    return `${m}:${remainder.padStart(5, '0')}`;
  };

  // SRT file import
  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (event) => {
      setImportText(event.target.result || '');
    };
    reader.readAsText(file, 'utf-8');
  };

  const handleImportSubmit = async (e) => {
    e.preventDefault();
    if (!importText.trim() || !project) return;
    setIsImporting(true);
    setImportError(null);
    try {
      const resp = await importSRTSubtitles({
        projectId: project.project_id,
        srtContent: importText.trim(),
        trackId: 'track_txt_1',
        offsetSeconds: 0,
        stylePreset: importPreset,
      });
      setShowImportModal(false);
      setImportText('');
      if (resp?.project && onProjectUpdated) {
        onProjectUpdated(resp.project);
      }
    } catch (err) {
      setImportError(err.message || 'Failed to parse and import SRT file.');
    } finally {
      setIsImporting(false);
    }
  };

  // SRT file export
  const handleExportSrt = async () => {
    if (!project) return;
    try {
      const srtData = await exportSRTSubtitles(project.project_id);
      const blob = new Blob([srtData], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${project.name || 'project'}_captions.srt`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      alert(`Export error: ${err.message}`);
    }
  };

  // AI Transcript Caption Generation
  const handleGenerateAiCaptions = async () => {
    const parentJobId = project?.parent_job_id || (jobs.length > 0 ? jobs[0].job_id : null);
    if (!parentJobId) {
      setAiError('No linked transcription job found. Create a project from an AI job first.');
      return;
    }
    setIsGeneratingAi(true);
    setAiError(null);
    try {
      const resp = await generateCaptionsFromTranscript({
        projectId: project.project_id,
        jobId: parentJobId,
        stylePreset: 'social_bold',
        trackId: 'track_txt_1',
      });
      if (resp?.project && onProjectUpdated) {
        onProjectUpdated(resp.project);
      }
    } catch (err) {
      setAiError(err.message || 'Failed generating captions from transcript.');
    } finally {
      setIsGeneratingAi(false);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Action Header */}
      <div style={{ padding: '10px', borderBottom: '1px solid var(--ed-border)', display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
        <button
          className="ed-btn ed-btn-ghost"
          style={{ fontSize: '11px', padding: '4px 8px' }}
          onClick={() => onAddCaption?.(playhead)}
        >
          + Add Caption
        </button>
        <button
          className="ed-btn ed-btn-ghost"
          style={{ fontSize: '11px', padding: '4px 8px' }}
          onClick={() => setShowImportModal(true)}
        >
          📥 Import SRT
        </button>
        <button
          className="ed-btn ed-btn-ghost"
          style={{ fontSize: '11px', padding: '4px 8px' }}
          onClick={handleExportSrt}
        >
          📤 Export SRT
        </button>
        <button
          className="ed-btn ed-btn-primary"
          style={{ fontSize: '11px', padding: '4px 8px' }}
          disabled={isGeneratingAi}
          onClick={handleGenerateAiCaptions}
          title="Auto-generate word/sentence captions from faster-whisper transcript"
        >
          {isGeneratingAi ? 'Generating...' : '✨ AI Captions'}
        </button>
      </div>

      {aiError && (
        <div style={{ padding: '8px', color: 'var(--ed-rose)', fontSize: '11px', backgroundColor: 'rgba(244, 63, 94, 0.1)' }}>
          {aiError}
        </div>
      )}

      {/* Captions List */}
      <div style={{ flex: 1, overflowY: 'auto', padding: '10px' }}>
        {sortedCaptions.map((cap, idx) => {
          const isSelected = cap.element_id === selectedTextId;
          const start = Number(cap.timeline_start) || 0;
          const dur = Number(cap.duration) || 1;

          return (
            <div
              key={cap.element_id}
              style={{
                backgroundColor: isSelected ? 'var(--ed-bg-hover)' : 'var(--ed-bg-panel)',
                border: isSelected ? '1px solid var(--ed-accent)' : '1px solid var(--ed-border)',
                borderRadius: 'var(--ed-radius-md)',
                padding: '8px',
                marginBottom: '8px',
                cursor: 'pointer',
              }}
              onClick={() => {
                onSelectText?.(cap.element_id);
                onPlayheadChange?.(start);
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '6px' }}>
                <span style={{ fontSize: '10px', fontFamily: 'var(--ed-font-mono)', color: 'var(--ed-cyan)' }}>
                  #{idx + 1} • {formatSeconds(start)} - {formatSeconds(start + dur)}
                </span>
                <button
                  className="ed-btn ed-btn-ghost"
                  style={{ padding: '0 4px', fontSize: '10px', color: 'var(--ed-rose)' }}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteText?.(cap.element_id);
                  }}
                  title="Delete caption"
                >
                  ✕
                </button>
              </div>

              <textarea
                className="ed-input"
                style={{ width: '100%', height: '44px', resize: 'vertical', fontSize: '11px' }}
                value={cap.text || ''}
                onChange={(e) => onUpdateText?.(cap.element_id, { text: e.target.value })}
                onClick={(e) => e.stopPropagation()}
              />
            </div>
          );
        })}

        {sortedCaptions.length === 0 && (
          <div style={{ textAlign: 'center', color: 'var(--ed-text-muted)', fontSize: '11px', marginTop: '30px' }}>
            No captions yet. Click "+ Add Caption" or "✨ AI Captions" to generate subtitles.
          </div>
        )}
      </div>

      {/* SRT Import Modal */}
      {showImportModal && (
        <div
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0,0,0,0.7)',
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
              width: '450px',
              padding: '20px',
            }}
          >
            <h3 style={{ margin: '0 0 12px 0', fontSize: '15px' }}>Import SRT Subtitles</h3>
            <input ref={fileInputRef} type="file" accept=".srt" onChange={handleFileChange} />
            <textarea
              className="ed-input"
              style={{ width: '100%', height: '120px', marginTop: '10px', fontSize: '11px' }}
              placeholder="Paste SRT subtitle text here or select a file above..."
              value={importText}
              onChange={(e) => setImportText(e.target.value)}
            />

            {importError && (
              <div style={{ color: 'var(--ed-rose)', fontSize: '11px', marginTop: '8px' }}>
                {importError}
              </div>
            )}

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '14px' }}>
              <button className="ed-btn ed-btn-ghost" onClick={() => setShowImportModal(false)}>
                Cancel
              </button>
              <button
                className="ed-btn ed-btn-primary"
                disabled={isImporting || !importText.trim()}
                onClick={handleImportSubmit}
              >
                {isImporting ? 'Importing...' : 'Confirm Import'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
