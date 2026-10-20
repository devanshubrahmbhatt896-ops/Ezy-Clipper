import React from 'react';

/**
 * AmbientAurora
 * Slow-moving blurred aurora background (2-3 large radial gradients at 6-10% opacity)
 * drifts over ~40s behind all interactive content.
 * Shifts toward cyan while processing is active and mint on completion.
 */
export default function AmbientAurora({ jobStatus = null }) {
  let state = 'idle';
  if (jobStatus) {
    if (['downloading', 'validating', 'transcribing', 'selecting', 'rendering', 'generating_thumbnails', 'finalizing'].includes(jobStatus.status)) {
      state = 'processing';
    } else if (jobStatus.status === 'completed') {
      state = 'completed';
    }
  }

  return (
    <div
      className="aurora-ambient-container"
      data-state={state}
      aria-hidden="true"
    >
      <div className="aurora-blob aurora-blob-1" />
      <div className="aurora-blob-2" />
      <div className="aurora-blob-3" />
    </div>
  );
}
