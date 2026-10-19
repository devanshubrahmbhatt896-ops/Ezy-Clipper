import React from 'react';

export default function EditorHeader({
  projectName,
  onNameChange,
  aspectRatio = '9:16',
  onAspectRatioChange,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  undoCount = 0,
  redoCount = 0,
  isDirty,
  isSaving,
  lastSavedTime,
  onSave,
  onOpenExport,
  onOpenProjectList,
  onOpenNewProject,
  onExit,
}) {
  return (
    <header className="modern-editor-header">
      {/* Left: Project Branding & Navigation */}
      <div className="modern-editor-header-left">
        <button
          className="ed-btn ed-btn-ghost"
          onClick={onExit}
          title="Return to Ezy-Clipper Dashboard"
        >
          ← Exit
        </button>

        <div style={{ height: '18px', width: '1px', backgroundColor: 'var(--ed-border)' }} />

        <input
          type="text"
          className="ed-input"
          style={{ width: '180px', fontWeight: 600 }}
          value={projectName || ''}
          onChange={(e) => onNameChange(e.target.value)}
          placeholder="Project Title"
          title="Edit project name"
        />

        <select
          className="ed-select"
          value={aspectRatio}
          onChange={(e) => onAspectRatioChange(e.target.value)}
          title="Aspect Ratio"
        >
          <option value="9:16">9:16 (Shorts/Reels/TikTok)</option>
          <option value="16:9">16:9 (Landscape YouTube)</option>
          <option value="1:1">1:1 (Square Feed)</option>
          <option value="4:5">4:5 (Portrait Feed)</option>
        </select>
      </div>

      {/* Center: Undo/Redo & Save Status */}
      <div className="modern-editor-header-center">
        <button
          className="ed-btn ed-btn-ghost"
          disabled={!canUndo}
          onClick={onUndo}
          title={`Undo (Ctrl+Z) [${undoCount} steps]`}
        >
          ↶ Undo
        </button>

        <button
          className="ed-btn ed-btn-ghost"
          disabled={!canRedo}
          onClick={onRedo}
          title={`Redo (Ctrl+Y) [${redoCount} steps]`}
        >
          ↷ Redo
        </button>

        <div style={{ height: '18px', width: '1px', backgroundColor: 'var(--ed-border)' }} />

        {isSaving ? (
          <span style={{ fontSize: '11px', color: 'var(--ed-cyan)' }}>Saving changes...</span>
        ) : isDirty ? (
          <button
            className="ed-btn ed-btn-ghost"
            style={{ fontSize: '11px', color: 'var(--ed-amber)' }}
            onClick={onSave}
            title="Click to save immediately"
          >
            ● Unsaved changes (Save)
          </button>
        ) : lastSavedTime ? (
          <span style={{ fontSize: '11px', color: 'var(--ed-text-muted)' }}>
            Saved at {lastSavedTime}
          </span>
        ) : null}
      </div>

      {/* Right: Project Switcher & Export */}
      <div className="modern-editor-header-right">
        <button
          className="ed-btn ed-btn-ghost"
          onClick={onOpenNewProject}
          title="Create a new video project"
        >
          + New Project
        </button>

        <button
          className="ed-btn ed-btn-ghost"
          onClick={onOpenProjectList}
          title="Switch between saved projects"
        >
          Projects ▾
        </button>

        <button
          className="ed-btn ed-btn-primary"
          onClick={onOpenExport}
          title="Render and export timeline to MP4"
        >
          Export Video ➔
        </button>
      </div>
    </header>
  );
}
