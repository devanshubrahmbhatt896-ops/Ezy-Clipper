import React, { useState, useEffect, useRef } from 'react';

/**
 * CommandPalette
 * Centered glass modal with fuzzy search over real destinations, projects, and actions.
 * Global shortcut: Ctrl+K / Cmd+K.
 */
export default function CommandPalette({
  isOpen,
  onClose,
  onNavigate,
  projects = [],
  onSelectProject,
  onNewProject,
  onImportMedia,
  onOpenStorageCleanup,
  onOpenCUDASetup,
}) {
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef(null);

  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 50);
    }
  }, [isOpen]);

  const staticActions = [
    {
      id: 'nav-projects',
      category: 'Navigation',
      title: 'Projects Hub',
      subtitle: 'View, filter, and organize all creative projects',
      icon: 'grid_view',
      action: () => { onNavigate('projects'); onClose(); },
    },
    {
      id: 'nav-create',
      category: 'Navigation',
      title: 'Create Clips',
      subtitle: 'Import video, select viral criteria, and generate candidates',
      icon: 'add_box',
      action: () => { onNavigate('create'); onClose(); },
    },
    {
      id: 'nav-processing',
      category: 'Navigation',
      title: 'Dedicated Processing Screen',
      subtitle: 'Inspect live 7-stage neural pipeline and streaming transcript',
      icon: 'neurology',
      action: () => { onNavigate('processing'); onClose(); },
    },
    {
      id: 'nav-results',
      category: 'Navigation',
      title: 'AI Results',
      subtitle: 'Review 3D cover-flow carousel and ranked hook scores',
      icon: 'auto_awesome',
      action: () => { onNavigate('generation'); onClose(); },
    },
    {
      id: 'nav-editor',
      category: 'Navigation',
      title: 'Professional Video Editor',
      subtitle: 'Multi-track timeline, safe-zone preview, and keyframes',
      icon: 'movie_edit',
      action: () => { onNavigate('editor'); onClose(); },
    },
    {
      id: 'nav-captions',
      category: 'Navigation',
      title: 'Caption Studio',
      subtitle: 'Style presets, word-level timing, and transcript editing',
      icon: 'subtitles',
      action: () => { onNavigate('captions'); onClose(); },
    },
    {
      id: 'nav-export',
      category: 'Navigation',
      title: 'Export Center',
      subtitle: 'Configure render presets, resolution, and hardware acceleration',
      icon: 'file_download',
      action: () => { onNavigate('export'); onClose(); },
    },
    {
      id: 'nav-settings',
      category: 'Navigation',
      title: 'Settings & Storage',
      subtitle: 'GPU telemetry, Whisper models, cache cleanup, and 3D quality',
      icon: 'settings',
      action: () => { onNavigate('settings'); onClose(); },
    },
    {
      id: 'act-new-project',
      category: 'Quick Actions',
      title: 'Create New Project',
      subtitle: 'Start a blank creative workspace',
      icon: 'create_new_folder',
      action: () => { onNewProject(); onClose(); },
    },
    {
      id: 'act-import-media',
      category: 'Quick Actions',
      title: 'Import Media Video',
      subtitle: 'Upload local MP4/MOV/MKV or paste public link',
      icon: 'upload_file',
      action: () => { onImportMedia(); onClose(); },
    },
    {
      id: 'act-storage-cleanup',
      category: 'System Diagnostics',
      title: 'Clean Safe Disk Cache',
      subtitle: 'Safely prune temporary render files and preview frames',
      icon: 'cleaning_services',
      action: () => { onOpenStorageCleanup(); onClose(); },
    },
    {
      id: 'act-cuda-setup',
      category: 'System Diagnostics',
      title: 'Hardware Acceleration Diagnostics',
      subtitle: 'Probe NVIDIA NVENC and CUDA speech transcription status',
      icon: 'memory',
      action: () => { onOpenCUDASetup(); onClose(); },
    },
  ];

  // Map real user projects into searchable items
  const projectActions = (projects || []).map((proj) => ({
    id: `proj-${proj.id}`,
    category: 'Recent Projects',
    title: proj.name,
    subtitle: `Project #${proj.id} • ${proj.media_pool?.length || 0} media assets`,
    icon: 'folder',
    action: () => {
      if (onSelectProject) onSelectProject(proj);
      onNavigate('editor');
      onClose();
    },
  }));

  const allItems = [...staticActions, ...projectActions];

  const filteredItems = query.trim()
    ? allItems.filter(
        (item) =>
          item.title.toLowerCase().includes(query.toLowerCase()) ||
          item.subtitle.toLowerCase().includes(query.toLowerCase()) ||
          item.category.toLowerCase().includes(query.toLowerCase())
      )
    : allItems;

  const handleKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev + 1) % Math.max(1, filteredItems.length));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex((prev) => (prev - 1 + filteredItems.length) % Math.max(1, filteredItems.length));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (filteredItems[selectedIndex]) {
        filteredItems[selectedIndex].action();
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
    }
  };

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Command Palette"
      onClick={onClose}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 200,
        backgroundColor: 'rgba(7, 8, 12, 0.72)',
        backdropFilter: 'blur(20px)',
        WebkitBackdropFilter: 'blur(20px)',
        display: 'flex',
        alignItems: 'flex-start',
        justifyContent: 'center',
        paddingTop: '12vh',
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: '580px',
          maxWidth: '92vw',
          maxHeight: '75vh',
          display: 'flex',
          flexDirection: 'column',
          backgroundColor: 'rgba(14, 16, 22, 0.92)',
          backdropFilter: 'blur(40px)',
          WebkitBackdropFilter: 'blur(40px)',
          border: '1px solid rgba(255, 255, 255, 0.12)',
          borderRadius: '24px',
          boxShadow: '0 32px 80px rgba(0, 0, 0, 0.8), 0 0 24px rgba(139, 124, 255, 0.15)',
          overflow: 'hidden',
          animation: 'paletteIn 0.22s cubic-bezier(0.2, 0.8, 0.2, 1) both',
        }}
      >
        {/* Search Input Bar */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '12px',
            padding: '16px 20px',
            borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
          }}
        >
          <span
            className="material-symbols-outlined"
            style={{ color: '#8B7CFF', fontSize: '22px' }}
          >
            search
          </span>
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Type a command, screen, or project name..."
            style={{
              flex: 1,
              background: 'transparent',
              border: 0,
              outline: 0,
              color: '#F4F5F9',
              fontFamily: "'Inter', 'Geist', sans-serif",
              fontSize: '15px',
              fontWeight: 500,
            }}
          />
          <kbd
            style={{
              fontFamily: "'JetBrains Mono', monospace",
              fontSize: '11px',
              color: '#9AA0B4',
              backgroundColor: 'rgba(255, 255, 255, 0.06)',
              border: '1px solid rgba(255, 255, 255, 0.1)',
              borderRadius: '6px',
              padding: '2px 7px',
            }}
          >
            ESC
          </kbd>
        </div>

        {/* Results List */}
        <div
          style={{
            flex: 1,
            overflowY: 'auto',
            padding: '10px 12px',
            display: 'flex',
            flexDirection: 'column',
            gap: '4px',
          }}
        >
          {filteredItems.length === 0 ? (
            <div
              style={{
                padding: '36px 20px',
                textAlign: 'center',
                color: '#9AA0B4',
                fontSize: '14px',
              }}
            >
              No commands or projects match &ldquo;{query}&rdquo;
            </div>
          ) : (
            filteredItems.map((item, idx) => {
              const isSelected = idx === selectedIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={item.action}
                  onMouseEnter={() => setSelectedIndex(idx)}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '14px',
                    padding: '10px 14px',
                    borderRadius: '14px',
                    backgroundColor: isSelected ? 'rgba(139, 124, 255, 0.14)' : 'transparent',
                    border: isSelected ? '1px solid rgba(139, 124, 255, 0.28)' : '1px solid transparent',
                    color: isSelected ? '#F4F5F9' : '#9AA0B4',
                    textAlign: 'left',
                    width: '100%',
                    cursor: 'pointer',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <span
                    className="material-symbols-outlined"
                    style={{
                      fontSize: '20px',
                      color: isSelected ? '#8B7CFF' : '#9AA0B4',
                    }}
                  >
                    {item.icon}
                  </span>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div
                      style={{
                        fontSize: '14px',
                        fontWeight: 500,
                        color: isSelected ? '#F4F5F9' : '#C9CBD6',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '8px',
                      }}
                    >
                      <span>{item.title}</span>
                      <span
                        style={{
                          fontSize: '10px',
                          textTransform: 'uppercase',
                          letterSpacing: '0.06em',
                          fontFamily: "'JetBrains Mono', monospace",
                          color: '#8B7CFF',
                          backgroundColor: 'rgba(139, 124, 255, 0.1)',
                          padding: '1px 6px',
                          borderRadius: '4px',
                        }}
                      >
                        {item.category}
                      </span>
                    </div>
                    <div
                      style={{
                        fontSize: '12px',
                        color: '#62687F',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        marginTop: '2px',
                      }}
                    >
                      {item.subtitle}
                    </div>
                  </div>
                  {isSelected && (
                    <span
                      style={{
                        fontFamily: "'JetBrains Mono', monospace",
                        fontSize: '11px',
                        color: '#8B7CFF',
                      }}
                    >
                      ↵
                    </span>
                  )}
                </button>
              );
            })
          )}
        </div>

        {/* Footer shortcuts helper */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '10px 20px',
            backgroundColor: 'rgba(7, 8, 12, 0.5)',
            borderTop: '1px solid rgba(255, 255, 255, 0.06)',
            fontSize: '11px',
            color: '#62687F',
            fontFamily: "'JetBrains Mono', monospace",
          }}
        >
          <div style={{ display: 'flex', gap: '14px' }}>
            <span>↑↓ Navigate</span>
            <span>↵ Select</span>
            <span>ESC Close</span>
          </div>
          <span>Aurora Glass Studio</span>
        </div>
      </div>

      <style>{`
        @keyframes paletteIn {
          from { opacity: 0; transform: translateY(-12px) scale(0.97); }
          to { opacity: 1; transform: translateY(0) scale(1); }
        }
      `}</style>
    </div>
  );
}
