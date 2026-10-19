import React, { useState } from 'react';

export default function ModernInspector({
  selectedClip,
  activeAsset,
  onUpdateClip,
  onTrimClip,
  tracks = [],
  selectedTextElement,
  onUpdateTextElement,
  onDeleteTextElement,
  campaignPresets = {},
  playhead = 0,
}) {
  const [activeTab, setActiveTab] = useState('transform'); // 'transform' | 'color' | 'effects' | 'keyframes' | 'audio'
  const [kfProp, setKfProp] = useState('position_x');
  const [kfInterp, setKfInterp] = useState('linear');
  const [kfVal, setKfVal] = useState(0);

  // ---------------------------------------------------------------------------
  // Case A: Text Element / Caption Selected
  // ---------------------------------------------------------------------------
  if (selectedTextElement) {
    const textElem = selectedTextElement;
    const start = Number(textElem.timeline_start) || 0;
    const dur = Number(textElem.duration) || 1;

    const handlePresetChange = (presetKey) => {
      const p = campaignPresets[presetKey];
      if (!p) return;
      onUpdateTextElement?.(textElem.element_id, {
        style_preset: presetKey,
        font_family: p.font_family || textElem.font_family,
        font_size: p.font_size || textElem.font_size,
        font_weight: p.font_weight || textElem.font_weight,
        italic: p.italic !== undefined ? p.italic : textElem.italic,
        color: p.color || textElem.color,
        opacity: p.opacity !== undefined ? p.opacity : textElem.opacity,
        background_color: p.background_color || textElem.background_color,
        background_opacity: p.background_opacity !== undefined ? p.background_opacity : textElem.background_opacity,
        outline_color: p.outline_color || textElem.outline_color,
        outline_width: p.outline_width !== undefined ? p.outline_width : textElem.outline_width,
      });
    };

    return (
      <div className="modern-editor-sidebar-right">
        <div style={{ padding: '12px', borderBottom: '1px solid var(--ed-border)' }}>
          <div style={{ fontSize: '13px', fontWeight: 600, color: 'var(--ed-cyan)' }}>
            💬 Text / Caption Element
          </div>
          <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>
            ID: {textElem.element_id}
          </div>
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: '12px' }}>
          {/* Text Content */}
          <div className="inspector-section">
            <div className="inspector-section-title">Text Content</div>
            <textarea
              className="ed-input"
              style={{ width: '100%', height: '60px', resize: 'vertical', fontSize: '12px' }}
              value={textElem.text || ''}
              onChange={(e) => onUpdateTextElement?.(textElem.element_id, { text: e.target.value })}
            />
          </div>

          {/* Style Presets */}
          {Object.keys(campaignPresets).length > 0 && (
            <div className="inspector-section">
              <div className="inspector-section-title">Campaign Style Preset</div>
              <select
                className="ed-select"
                style={{ width: '100%' }}
                value={textElem.style_preset || ''}
                onChange={(e) => handlePresetChange(e.target.value)}
              >
                <option value="">-- Custom Styles --</option>
                {Object.keys(campaignPresets).map((k) => (
                  <option key={k} value={k}>
                    {campaignPresets[k].name || k}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Typography */}
          <div className="inspector-section">
            <div className="inspector-section-title">Typography & Color</div>
            <div className="inspector-field-row">
              <span className="inspector-label">Font Family</span>
              <select
                className="ed-select"
                value={textElem.font_family || 'Arial'}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { font_family: e.target.value })}
              >
                <option value="Arial">Arial</option>
                <option value="Inter">Inter</option>
                <option value="Impact">Impact (Meme/Bold)</option>
                <option value="Trebuchet MS">Trebuchet MS</option>
                <option value="Georgia">Georgia</option>
                <option value="Courier New">Courier New</option>
              </select>
            </div>

            <div className="inspector-field-row">
              <span className="inspector-label">Font Size ({textElem.font_size || 48}px)</span>
              <input
                type="range"
                className="inspector-slider"
                min="12"
                max="120"
                value={textElem.font_size || 48}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { font_size: parseInt(e.target.value, 10) })}
              />
            </div>

            <div className="inspector-field-row">
              <span className="inspector-label">Text Color</span>
              <input
                type="color"
                value={textElem.color || '#ffffff'}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { color: e.target.value })}
              />
            </div>

            <div className="inspector-field-row">
              <span className="inspector-label">Background Pill</span>
              <input
                type="color"
                value={textElem.background_color || '#000000'}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { background_color: e.target.value })}
              />
            </div>

            <div className="inspector-field-row">
              <span className="inspector-label">Bg Opacity ({Math.round((textElem.background_opacity || 0) * 100)}%)</span>
              <input
                type="range"
                className="inspector-slider"
                min="0"
                max="1"
                step="0.05"
                value={textElem.background_opacity || 0}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { background_opacity: parseFloat(e.target.value) })}
              />
            </div>
          </div>

          {/* Transform & Timing */}
          <div className="inspector-section">
            <div className="inspector-section-title">Position & Timing</div>
            <div className="inspector-field-row">
              <span className="inspector-label">Position X / Y</span>
              <div style={{ display: 'flex', gap: '4px' }}>
                <input
                  type="number"
                  className="ed-input"
                  style={{ width: '60px' }}
                  value={textElem.position_x || 0}
                  onChange={(e) => onUpdateTextElement?.(textElem.element_id, { position_x: parseFloat(e.target.value) || 0 })}
                />
                <input
                  type="number"
                  className="ed-input"
                  style={{ width: '60px' }}
                  value={textElem.position_y || 0}
                  onChange={(e) => onUpdateTextElement?.(textElem.element_id, { position_y: parseFloat(e.target.value) || 0 })}
                />
              </div>
            </div>

            <div className="inspector-field-row">
              <span className="inspector-label">Scale ({Number(textElem.scale || 1).toFixed(2)})</span>
              <input
                type="range"
                className="inspector-slider"
                min="0.2"
                max="3.0"
                step="0.05"
                value={textElem.scale || 1.0}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { scale: parseFloat(e.target.value) })}
              />
            </div>

            <div className="inspector-field-row">
              <span className="inspector-label">Rotation ({textElem.rotation || 0}°)</span>
              <input
                type="range"
                className="inspector-slider"
                min="-180"
                max="180"
                step="5"
                value={textElem.rotation || 0}
                onChange={(e) => onUpdateTextElement?.(textElem.element_id, { rotation: parseInt(e.target.value, 10) })}
              />
            </div>
          </div>
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------------------------
  // Case B: Media Clip Selected
  // ---------------------------------------------------------------------------
  if (selectedClip) {
    const clip = selectedClip;
    const t = clip.transform || {};
    const c = clip.color_adjustments || {};
    const ef = clip.effects || {};

    const handleResetColor = () => {
      onUpdateClip?.(clip.clip_id, {
        color_adjustments: {
          brightness: 0.0,
          contrast: 1.0,
          saturation: 1.0,
          temperature: 0.0,
          tint: 0.0,
          highlights: 0.0,
          shadows: 0.0,
          enabled: true,
        },
      });
    };

    return (
      <div className="modern-editor-sidebar-right">
        {/* Clip Title */}
        <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--ed-border)' }}>
          <div style={{ fontSize: '13px', fontWeight: 600, color: 'var(--ed-accent)' }}>
            🎬 {clip.name || 'Video Clip'}
          </div>
          <div style={{ fontSize: '10px', color: 'var(--ed-text-muted)' }}>
            Source: {activeAsset?.name || clip.source_id}
          </div>
        </div>

        {/* Sub-tabs */}
        <div className="modern-editor-tabs-bar">
          <button
            className={`modern-editor-tab-btn ${activeTab === 'transform' ? 'active' : ''}`}
            onClick={() => setActiveTab('transform')}
            title="Transform & Timing"
          >
            📐 Transform
          </button>
          <button
            className={`modern-editor-tab-btn ${activeTab === 'color' ? 'active' : ''}`}
            onClick={() => setActiveTab('color')}
            title="Color Grading"
          >
            🎨 Color
          </button>
          <button
            className={`modern-editor-tab-btn ${activeTab === 'effects' ? 'active' : ''}`}
            onClick={() => setActiveTab('effects')}
            title="Visual Effects"
          >
            ✨ FX
          </button>
          <button
            className={`modern-editor-tab-btn ${activeTab === 'audio' ? 'active' : ''}`}
            onClick={() => setActiveTab('audio')}
            title="Audio Controls"
          >
            🔊 Audio
          </button>
        </div>

        {/* Tab Content */}
        <div style={{ flex: 1, overflowY: 'auto', padding: '12px' }}>
          {/* Tab 1: Transform & Timing */}
          {activeTab === 'transform' && (
            <div>
              <div className="inspector-section">
                <div className="inspector-section-title">Canvas Fitting</div>
                <div className="inspector-field-row">
                  <span className="inspector-label">Fit Mode</span>
                  <select
                    className="ed-select"
                    value={ef.fitting_mode || 'fit'}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        effects: { ...ef, fitting_mode: e.target.value },
                      })
                    }
                  >
                    <option value="fit">Fit to Aspect Ratio</option>
                    <option value="fill">Fill (Crop to Canvas)</option>
                    <option value="stretch">Stretch</option>
                  </select>
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Track</span>
                  <select
                    className="ed-select"
                    value={clip.track_id}
                    onChange={(e) => onUpdateClip?.(clip.clip_id, { track_id: e.target.value })}
                  >
                    {tracks.map((tr) => (
                      <option key={tr.track_id} value={tr.track_id}>
                        {tr.name} ({tr.track_type})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="inspector-section">
                <div className="inspector-section-title">Position & Rotation</div>
                <div className="inspector-field-row">
                  <span className="inspector-label">Pos X / Y</span>
                  <div style={{ display: 'flex', gap: '4px' }}>
                    <input
                      type="number"
                      className="ed-input"
                      style={{ width: '60px' }}
                      value={t.position_x || 0}
                      onChange={(e) =>
                        onUpdateClip?.(clip.clip_id, {
                          transform: { ...t, position_x: parseFloat(e.target.value) || 0 },
                        })
                      }
                    />
                    <input
                      type="number"
                      className="ed-input"
                      style={{ width: '60px' }}
                      value={t.position_y || 0}
                      onChange={(e) =>
                        onUpdateClip?.(clip.clip_id, {
                          transform: { ...t, position_y: parseFloat(e.target.value) || 0 },
                        })
                      }
                    />
                  </div>
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Scale ({Number(t.scale || 1).toFixed(2)})</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0.2"
                    max="3.0"
                    step="0.05"
                    value={t.scale || 1.0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        transform: { ...t, scale: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Rotation ({t.rotation || 0}°)</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="-180"
                    max="180"
                    step="5"
                    value={t.rotation || 0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        transform: { ...t, rotation: parseInt(e.target.value, 10) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Opacity ({Math.round((t.opacity !== undefined ? t.opacity : 1) * 100)}%)</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0"
                    max="1"
                    step="0.05"
                    value={t.opacity !== undefined ? t.opacity : 1.0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        transform: { ...t, opacity: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>
              </div>

              <div className="inspector-section">
                <div className="inspector-section-title">Timing (Seconds)</div>
                <div className="inspector-field-row">
                  <span className="inspector-label">Timeline Start</span>
                  <input
                    type="number"
                    step="0.1"
                    className="ed-input"
                    style={{ width: '80px' }}
                    value={Number(clip.timeline_start || 0).toFixed(2)}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, { timeline_start: parseFloat(e.target.value) || 0 })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Duration</span>
                  <span style={{ fontFamily: 'var(--ed-font-mono)', fontSize: '12px' }}>
                    {Number(clip.duration || 0).toFixed(2)}s
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Tab 2: Color Grading */}
          {activeTab === 'color' && (
            <div>
              <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '8px' }}>
                <button
                  className="ed-btn ed-btn-ghost"
                  style={{ fontSize: '10px', padding: '2px 6px' }}
                  onClick={handleResetColor}
                >
                  Reset to Neutral
                </button>
              </div>

              <div className="inspector-section">
                <div className="inspector-field-row">
                  <span className="inspector-label">Brightness</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="-0.5"
                    max="0.5"
                    step="0.02"
                    value={c.brightness || 0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        color_adjustments: { ...c, brightness: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Contrast</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0.5"
                    max="2.0"
                    step="0.05"
                    value={c.contrast !== undefined ? c.contrast : 1.0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        color_adjustments: { ...c, contrast: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Saturation</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0"
                    max="2.0"
                    step="0.05"
                    value={c.saturation !== undefined ? c.saturation : 1.0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        color_adjustments: { ...c, saturation: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Highlights</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="-0.5"
                    max="0.5"
                    step="0.02"
                    value={c.highlights || 0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        color_adjustments: { ...c, highlights: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Shadows</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="-0.5"
                    max="0.5"
                    step="0.02"
                    value={c.shadows || 0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        color_adjustments: { ...c, shadows: parseFloat(e.target.value) },
                      })
                    }
                  />
                </div>
              </div>
            </div>
          )}

          {/* Tab 3: Visual Effects */}
          {activeTab === 'effects' && (
            <div>
              <div className="inspector-section">
                <div className="inspector-field-row">
                  <span className="inspector-label">Gaussian Blur ({ef.blur || 0}px)</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0"
                    max="30"
                    value={ef.blur || 0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        effects: { ...ef, blur: parseInt(e.target.value, 10) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <span className="inspector-label">Vignette ({ef.vignette || 0})</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0"
                    max="100"
                    value={ef.vignette || 0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, {
                        effects: { ...ef, vignette: parseInt(e.target.value, 10) },
                      })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px' }}>
                    <input
                      type="checkbox"
                      checked={!!ef.grayscale}
                      onChange={(e) =>
                        onUpdateClip?.(clip.clip_id, {
                          effects: { ...ef, grayscale: e.target.checked },
                        })
                      }
                    />
                    Monochrome Grayscale
                  </label>
                </div>

                <div className="inspector-field-row">
                  <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px' }}>
                    <input
                      type="checkbox"
                      checked={!!ef.sepia}
                      onChange={(e) =>
                        onUpdateClip?.(clip.clip_id, {
                          effects: { ...ef, sepia: e.target.checked },
                        })
                      }
                    />
                    Vintage Sepia
                  </label>
                </div>
              </div>
            </div>
          )}

          {/* Tab 4: Audio Controls */}
          {activeTab === 'audio' && (
            <div>
              <div className="inspector-section">
                <div className="inspector-field-row">
                  <span className="inspector-label">Volume ({Math.round((clip.volume !== undefined ? clip.volume : 1) * 100)}%)</span>
                  <input
                    type="range"
                    className="inspector-slider"
                    min="0"
                    max="2.0"
                    step="0.05"
                    value={clip.volume !== undefined ? clip.volume : 1.0}
                    onChange={(e) =>
                      onUpdateClip?.(clip.clip_id, { volume: parseFloat(e.target.value) })
                    }
                  />
                </div>

                <div className="inspector-field-row">
                  <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px' }}>
                    <input
                      type="checkbox"
                      checked={!!clip.muted}
                      onChange={(e) =>
                        onUpdateClip?.(clip.clip_id, { muted: e.target.checked })
                      }
                    />
                    Mute Clip Audio
                  </label>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------------------------
  // Case C: Empty Selection
  // ---------------------------------------------------------------------------
  return (
    <div
      className="modern-editor-sidebar-right"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        textAlign: 'center',
        padding: '24px',
        color: 'var(--ed-text-muted)',
      }}
    >
      <div>
        <div style={{ fontSize: '28px', marginBottom: '8px', opacity: 0.4 }}>⚙</div>
        <div style={{ fontSize: '12px', fontWeight: 600 }}>Properties Inspector</div>
        <div style={{ fontSize: '11px', marginTop: '4px' }}>
          Select a clip or text element on the timeline to edit transforms, timing, color, or audio.
        </div>
      </div>
    </div>
  );
}
