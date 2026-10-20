import React from 'react';
import ModernVideoEditor from '../editor/ModernVideoEditor';

/**
 * Screen 4: Professional Clip Editor
 * Stitch Reference: 7afd11880e64413087ff11701516a137
 *
 * Implements full desktop NLE workspace:
 * - Media Bin (left)
 * - 9:16 Vertical canvas with speaker face tracking gizmo (center)
 * - Transform and properties inspector (right)
 * - Multi-track timeline commanding ~48% vertical height (C1, V2, V1, A1, A2)
 * - High-precision timeline scrubbing and magnetic snapping
 * - 1366x768 responsive layout protection
 */
export default function EditorWorkspace({
  initialProjectId,
  onExitEditor,
  jobs = [],
}) {
  return (
    <div
      className="flex-1 flex flex-col overflow-hidden w-full h-full"
      style={{
        backgroundColor: 'var(--canvas-graphite)',
        color: 'var(--text-primary)',
      }}
    >
      <ModernVideoEditor
        initialProjectId={initialProjectId}
        onExitEditor={onExitEditor}
        jobs={jobs}
      />
    </div>
  );
}
