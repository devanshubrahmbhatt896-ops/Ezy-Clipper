import React from 'react';
import ModernVideoEditor from './ModernVideoEditor';

/**
 * Clipper AI Video Editor Shell (Phase 5 Replacement).
 * Integrates the modern multi-track editor architecture, audio waveforms,
 * interactive canvas gizmo, and optimistic concurrency versioning.
 */
export default function VideoEditor({
  initialProjectId,
  onExitEditor,
  jobs = [],
}) {
  return (
    <ModernVideoEditor
      initialProjectId={initialProjectId}
      onExitEditor={onExitEditor}
      jobs={jobs}
    />
  );
}
