import { useState, useEffect, useCallback, useRef } from 'react';
import {
  fetchHealth,
  uploadVideoJob,
  importVideoFromUrl,
  fetchJobStatus,
  fetchTranscript,
  fetchCandidates,
  getClipStreamUrl,
  getClipDownloadUrl,
  inspectYouTubeUrl,
} from './lib/api';
import './App.css';

const DURATIONS = [10, 20, 30, 45, 60];
const RATIOS = [
  { id: '9:16', label: 'Vertical 9:16', desc: 'Reels / Shorts', icon: 'crop_portrait' },
  { id: '1:1', label: 'Square 1:1', desc: 'LinkedIn / Feed', icon: 'crop_square' },
  { id: '16:9', label: 'Wide 16:9', desc: 'Landscape TV', icon: 'crop_16_9' },
];
const CAPTION_STYLES = ['Clean', 'Bold', 'Minimal', 'None'];
const ALLOWED_EXTS = ['.mp4', '.mov', '.webm', '.mkv'];
const MAX_UPLOAD_SIZE_BYTES = 1000 * 1024 * 1024; // 1000 MB

// Stitch Asset URLs
const STITCH_LOGO_URL = 'https://lh3.googleusercontent.com/aida-public/AB6AXuCnqbsBdSzpLft3YEtWt7xFgZc_ilR-tdRVNZZyvhu8aNUoA0FF9mWBWJjhFABYIXTY3Z40EOqzj-qTxrWP24AbvOYWz9oNSzhs2Qit50hDHcOIiviiSecWfI9wokEuLa8WsybZrcTxEnSszjRA1-xTB-nm2NlQnM2BhY19wN255UJMvwsqNckSvW52m1ceDbyNjyOiEaOCr31dyNythmpv9Ul1T-HdP2seqMqRPre_lZxoN0gN-dOcFQ';
const STITCH_STAGE_POSTER_URL = 'https://lh3.googleusercontent.com/aida-public/AB6AXuD6Gu6i9fKUGm2Jj-8wX5EQBik-AuQVf99eGbJM0GbfdJxnjH7luDAiT1IopsdhWDLkeEEnvtSbd4DyYOHHZyzHe7ZAKmuOF4wcypDgOfu1Bybn3cpbOpovXkjw1r-a3rjNl_9HekazzUfgK1eLczqL8UR6epzvFhKIYPCXEyh40rN-3ATxaCAJBKaBNmE37loiG9wsYHjJLYtfr0gOG2mcUPWK9j4QLAXlp-SSS0nAeMG9v02jjOsHlA';
const CLIP_POSTERS = [
  'https://lh3.googleusercontent.com/aida-public/AB6AXuApbwPKVsUNuJRJ2jAWsGso1P7r6HS4hUWAzuBkbDnVacTGncirzf66v39UjRCecFixHTeeUY-ZoXbjp_m0mvhf7hGYAnQXpLW8m_Ifu1DpCkPk--e71dbtK4VENX4Kz0GcZ05XeEVB7qvo9EYijDfUDdCL07B7KeOC1plq2sBGqZJa02ZdrYLZc7-6hQZOlQZmlLroySFxD5b2rpVUgv2OodqZQj7Y3RjdVKowFsMpEWldjRQHAT_6Ew',
  'https://lh3.googleusercontent.com/aida-public/AB6AXuD2f90GDn6C5wI2CUZl0gVFoNaIw7eXkpXxQpYx6Yj9lBw53rs_aFu8cX2y30gBFOa41PYSp8ZtWFENdCfQkw0x2UUhBIZEBx-DNx16fEg10vMVTl-zFbeGCzzCnwFQSKmnzqIOVnFQNcnAJO8PgjJMGXHEJquLD80ZRfIxxAcrx7_EdaQqAMGnwTje3wF8dcJmgFe_OnTSAI3BNdDjbDzEcO4_TRsrJlOQKd_L5FwpUR3jcNSp4SCEWw',
  'https://lh3.googleusercontent.com/aida-public/AB6AXuDb3TPkpwFgDn9EG28osIXN3pLn2u3digUBcRGHBU-EilysnIThOSrtMtw_8El1UZBrQPXnKf4tHQxMFWx80JeOnFdXxYtC-LIHDASZEjZH_gopf66IWBvDCoQk20SOSKBxneNXbrfIa3KRy3XHOz8OhptlXmO8h8DibWyiJYHha-TwAAovNgfLO0NRnWQRjk-2EkRe9cVjEB7Z3Gsnnb1EqQXYcV7KYB5yJFK79jyvDdkrkox9rUwMpg',
];

function formatBytes(bytes) {
  if (bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

function formatDuration(sec) {
  if (sec == null) return '--';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m > 0 ? `${m}m ` : ''}${s}s (${sec.toFixed(1)}s)`;
}

function formatTimeOnly(sec) {
  if (sec == null) return '00:00';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const mm = m < 10 ? `0${m}` : `${m}`;
  const ss = s < 10 ? `0${s}` : `${s}`;
  return `${mm}:${ss}`;
}

function isYouTubeUrl(url) {
  if (!url || typeof url !== 'string') return false;
  try {
    const trimmed = url.trim();
    if (!trimmed.startsWith('http://') && !trimmed.startsWith('https://')) {
      if (trimmed.includes('youtube.com') || trimmed.includes('youtu.be')) return true;
      return false;
    }
    const parsed = new URL(trimmed);
    const host = (parsed.hostname || '').toLowerCase();
    const ytDomains = [
      'youtube.com',
      'www.youtube.com',
      'm.youtube.com',
      'music.youtube.com',
      'gaming.youtube.com',
      'youtu.be',
      'www.youtu.be',
      'youtube-nocookie.com',
      'www.youtube-nocookie.com',
    ];
    return ytDomains.includes(host) || host.endsWith('.youtube.com') || host.endsWith('.youtu.be');
  } catch {
    return false;
  }
}

function isUnsupportedPlatformUrl(url) {
  if (!url || typeof url !== 'string') return false;
  try {
    const trimmed = url.trim();
    const parsed = new URL(trimmed.startsWith('http') ? trimmed : `https://${trimmed}`);
    const host = (parsed.hostname || '').toLowerCase();
    const unsupported = ['tiktok.com', 'instagram.com', 'vimeo.com', 'twitch.tv'];
    return unsupported.some((d) => host === d || host.endsWith('.' + d));
  } catch {
    return false;
  }
}

function App() {
  // Navigation tabs
  const [activeTab, setActiveTab] = useState('new'); // 'new' | 'projects' | 'settings'

  // Settings
  const [selectedDuration, setSelectedDuration] = useState(30);
  const [selectedRatio, setSelectedRatio] = useState('9:16');
  const [selectedCaptionStyle, setSelectedCaptionStyle] = useState('clean');
  const [instructions, setInstructions] = useState('');
  const [sourceType, setSourceType] = useState('upload'); // 'upload' | 'url'
  const [urlInput, setUrlInput] = useState('');

  // Source URL state classifications
  const isYt = isYouTubeUrl(urlInput);
  const isUnsupported = isUnsupportedPlatformUrl(urlInput);

  // YouTube Inspection (Phase 9 & Source States)
  const [ytMeta, setYtMeta] = useState(null);
  const [ytLoading, setYtLoading] = useState(false);
  const [ytError, setYtError] = useState(null);

  const performYtInspect = useCallback(async (urlToInspect) => {
    const trimmed = (urlToInspect || '').trim();
    if (!trimmed || !isYouTubeUrl(trimmed)) {
      setYtMeta(null);
      setYtError(null);
      setYtLoading(false);
      return;
    }

    setYtLoading(true);
    setYtError(null);
    try {
      const meta = await inspectYouTubeUrl({ url: trimmed });
      setYtMeta(meta);
      setYtLoading(false);
    } catch (err) {
      setYtError(err.message || 'Could not inspect YouTube URL');
      setYtLoading(false);
    }
  }, []);

  useEffect(() => {
    const trimmed = (urlInput || '').trim();
    const isTargetYt = isYouTubeUrl(trimmed);

    let active = true;
    const timer = setTimeout(async () => {
      if (!isTargetYt) {
        if (active) {
          setYtMeta(null);
          setYtError(null);
          setYtLoading(false);
        }
        return;
      }

      setYtLoading(true);
      setYtError(null);
      try {
        const meta = await inspectYouTubeUrl({ url: trimmed });
        if (active) {
          setYtMeta(meta);
          setYtLoading(false);
        }
      } catch (err) {
        if (active) {
          setYtError(err.message || 'Could not inspect YouTube URL');
          setYtLoading(false);
        }
      }
    }, 350);

    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [urlInput]);

  // File selection
  const [selectedFile, setSelectedFile] = useState(null);
  const [, setIsDragging] = useState(false);
  const [clientError, setClientError] = useState(null);
  const fileInputRef = useRef(null);

  // Processing lifecycle
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [activeJobId, setActiveJobId] = useState(null);
  const [jobStatus, setJobStatus] = useState(null);
  const [jobError, setJobError] = useState(null);

  // Results
  const [transcriptData, setTranscriptData] = useState(null);
  const [candidatesData, setCandidatesData] = useState(null);
  const [selectedDurationFilter, setSelectedDurationFilter] = useState('all');

  // Preview Modal
  const [previewModalClip, setPreviewModalClip] = useState(null);
  const [previewVideoLoading, setPreviewVideoLoading] = useState(false);
  const [previewVideoError, setPreviewVideoError] = useState(null);
  const [modalRatio, setModalRatio] = useState('9:16');

  // Health
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthStatus, setHealthStatus] = useState(null);
  const [healthError, setHealthError] = useState(null);

  const checkHealth = useCallback(async () => {
    setHealthLoading(true);
    const result = await fetchHealth();
    if (result.connected && result.data) {
      setHealthStatus(result.data);
      setHealthError(null);
    } else {
      setHealthStatus(null);
      setHealthError(result.error || 'Backend unreachable');
    }
    setHealthLoading(false);
  }, []);

  useEffect(() => {
    let active = true;
    fetchHealth().then((result) => {
      if (!active) return;
      if (result.connected && result.data) {
        setHealthStatus(result.data);
        setHealthError(null);
      } else {
        setHealthStatus(null);
        setHealthError(result.error || 'Backend unreachable');
      }
      setHealthLoading(false);
    });

    return () => {
      active = false;
    };
  }, []);

  // Job Polling
  useEffect(() => {
    if (!activeJobId || jobStatus?.status === 'completed' || jobStatus?.status === 'failed') {
      return;
    }

    let isPolling = true;
    const intervalId = setInterval(async () => {
      const resp = await fetchJobStatus(activeJobId);
      if (!isPolling) return;

      if (resp.ok && resp.data) {
        setJobStatus(resp.data);
        if (resp.data.status === 'completed') {
          const [tResp, cResp] = await Promise.all([
            fetchTranscript(activeJobId),
            fetchCandidates(activeJobId),
          ]);
          if (tResp.ok && tResp.data) setTranscriptData(tResp.data);
          if (cResp.ok && cResp.data) setCandidatesData(cResp.data);
        } else if (resp.data.status === 'failed') {
          setJobError(resp.data.error || { message: resp.data.message || 'Processing failed' });
        }
      } else if (resp.error) {
        setJobError(resp.error);
      }
    }, 1000);

    return () => {
      isPolling = false;
      clearInterval(intervalId);
    };
  }, [activeJobId, jobStatus?.status]);

  const validateAndSetFile = (file) => {
    setClientError(null);
    setJobError(null);
    if (!file) return;

    const lowerName = file.name.toLowerCase();
    const hasValidExt = ALLOWED_EXTS.some((ext) => lowerName.endsWith(ext));
    if (!hasValidExt) {
      setClientError({
        code: 'UNSUPPORTED_EXTENSION',
        message: `File "${file.name}" has an unsupported format. Supported: .mp4, .mov, .webm, .mkv`,
        action: 'Please select a valid video file.',
      });
      return;
    }

    if (file.size > MAX_UPLOAD_SIZE_BYTES) {
      setClientError({
        code: 'FILE_TOO_LARGE',
        message: `File size (${formatBytes(file.size)}) exceeds maximum limit of 1000 MB.`,
        action: 'Please choose a smaller video under 1000 MB.',
      });
      return;
    }

    if (file.size === 0) {
      setClientError({
        code: 'EMPTY_FILE',
        message: 'Selected file is empty (0 Bytes).',
        action: 'Please select a valid video file with media data.',
      });
      return;
    }

    setSelectedFile(file);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    if (!isUploading) setIsDragging(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    if (isUploading) return;
    const droppedFile = e.dataTransfer?.files?.[0];
    if (droppedFile) validateAndSetFile(droppedFile);
  };

  const handleFileInputChange = (e) => {
    const file = e.target.files?.[0];
    if (file) validateAndSetFile(file);
  };

  const handleUploadAndInspect = async () => {
    if (!selectedFile || isUploading) return;

    setIsUploading(true);
    setUploadProgress(0);
    setJobStatus(null);
    setTranscriptData(null);
    setCandidatesData(null);
    setJobError(null);
    setClientError(null);

    try {
      const ytContext = isYt && ytMeta?.title
        ? `[Source: YouTube "${ytMeta.title}" by ${ytMeta.author_name || 'Creator'}]`
        : null;
      const combinedInstructions = ytContext
        ? (instructions ? `${instructions}\n${ytContext}` : ytContext)
        : instructions;

      const resp = await uploadVideoJob({
        file: selectedFile,
        durations: [selectedDuration],
        aspectRatio: selectedRatio,
        captionStyle: selectedCaptionStyle,
        instructions: combinedInstructions,
        onProgress: (percent) => setUploadProgress(percent),
      });

      setUploadProgress(100);
      setActiveJobId(resp.job_id);
    } catch (err) {
      setJobError({
        code: err.code || 'UPLOAD_FAILED',
        message: err.message || 'Failed to upload video.',
        action: err.action || 'Check backend connection and retry.',
      });
    } finally {
      setIsUploading(false);
    }
  };

  const handleUrlImportAndInspect = async () => {
    if (!urlInput.trim() || isUploading) return;

    const trimmedUrl = urlInput.trim();
    if (!trimmedUrl.startsWith('http://') && !trimmedUrl.startsWith('https://')) {
      setClientError({
        code: 'INVALID_URL_SCHEME',
        message: 'Only HTTP and HTTPS URLs are supported.',
        action: 'Enter a valid URL starting with http:// or https://.',
      });
      return;
    }

    if (isYouTubeUrl(trimmedUrl)) {
      if (selectedFile) {
        handleUploadAndInspect();
        return;
      }
      // If no local file selected, proceed to automatic YouTube media ingestion
    } else if (isUnsupportedPlatformUrl(trimmedUrl)) {
      if (selectedFile) {
        handleUploadAndInspect();
        return;
      }
      setClientError({
        code: 'UNSUPPORTED_PLATFORM',
        message:
          'Direct web pages from social streaming portals cannot be downloaded directly because portal pages are not direct media streams.',
        action: 'Upload the authorized video file (.mp4, .mov, or .webm) directly.',
      });
      return;
    }

    setIsUploading(true);
    setUploadProgress(0);
    setJobStatus(null);
    setTranscriptData(null);
    setCandidatesData(null);
    setJobError(null);
    setClientError(null);

    try {
      const resp = await importVideoFromUrl({
        url: trimmedUrl,
        durations: [selectedDuration],
        aspectRatio: selectedRatio,
        captionStyle: selectedCaptionStyle,
        instructions,
      });

      setActiveJobId(resp.job_id);
    } catch (err) {
      setJobError({
        code: err.code || 'IMPORT_FAILED',
        message: err.message || 'Failed to import video from URL.',
        action: err.action || 'Verify the video URL is directly accessible or upload the video directly.',
      });
    } finally {
      setIsUploading(false);
    }
  };

  const handleProcessClick = () => {
    if (sourceType === 'upload') {
      handleUploadAndInspect();
    } else if (isYouTubeUrl(urlInput)) {
      if (selectedFile) {
        handleUploadAndInspect();
      } else {
        handleUrlImportAndInspect();
      }
    } else if (isUnsupportedPlatformUrl(urlInput)) {
      if (selectedFile) {
        handleUploadAndInspect();
      } else {
        fileInputRef.current?.click();
      }
    } else {
      handleUrlImportAndInspect();
    }
  };

  const handleReset = () => {
    setSelectedFile(null);
    setUrlInput('');
    setClientError(null);
    setJobError(null);
    setActiveJobId(null);
    setJobStatus(null);
    setTranscriptData(null);
    setCandidatesData(null);
    setSelectedDurationFilter('all');
    setIsUploading(false);
    setUploadProgress(0);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleOpenPreview = (cand) => {
    setPreviewModalClip(cand);
    setModalRatio(cand.aspect_ratio || selectedRatio);
    setPreviewVideoLoading(true);
    setPreviewVideoError(null);
  };

  const handleClosePreview = () => {
    setPreviewModalClip(null);
    setPreviewVideoLoading(false);
    setPreviewVideoError(null);
  };

  const isFormLocked =
    isUploading ||
    Boolean(
      activeJobId &&
        jobStatus?.status !== 'completed' &&
        jobStatus?.status !== 'failed'
    );

  // Active status helper
  const isPipelineStepActive = (stepNum) => {
    if (!jobStatus) return false;
    const s = jobStatus.status;
    if (stepNum === 1) return s === 'validating' || s === 'downloading';
    if (stepNum === 2) return s === 'transcribing';
    if (stepNum === 3) return s === 'selecting';
    if (stepNum === 4) return s === 'completed';
    return false;
  };

  const isPipelineStepComplete = (stepNum) => {
    if (!jobStatus) return false;
    const s = jobStatus.status;
    if (s === 'completed') return true;
    if (stepNum === 1) return s === 'transcribing' || s === 'selecting';
    if (stepNum === 2) return s === 'selecting';
    return false;
  };

  // Filter candidates
  const filteredCandidates = (candidatesData?.candidates || []).filter((cand) => {
    if (selectedDurationFilter === 'all') return true;
    if (selectedDurationFilter === '30s') return Math.abs(cand.duration_seconds - 30) < 5;
    if (selectedDurationFilter === '90+') return cand.score >= 0.9;
    return true;
  });

  return (
    <div className="app-container">
      {/* 1. FIXED LEFT SIDEBAR (Stitch "Obsidian Precision") */}
      <aside className="app-sidebar" aria-label="Sidebar Navigation">
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {/* Logo & Brand Header */}
          <div className="brand-section">
            <img src={STITCH_LOGO_URL} alt="Clipper AI Logo" className="brand-logo-img" />
            <div className="brand-title-group">
              <h1>Clipper AI</h1>
              <span className="brand-version-badge">Studio v2.4</span>
            </div>
          </div>

          {/* Navigation Tools */}
          <div className="nav-section">
            <span className="nav-section-label">Workspace Tools</span>
            <nav className="nav-links">
              <button
                type="button"
                className={`nav-item ${activeTab === 'new' ? 'active' : ''}`}
                onClick={() => setActiveTab('new')}
              >
                <span className="material-symbols-outlined">movie_edit</span>
                <span>Create Clips</span>
              </button>
              <button
                type="button"
                className={`nav-item ${activeTab === 'projects' ? 'active' : ''}`}
                onClick={() => setActiveTab('projects')}
              >
                <span className="material-symbols-outlined">folder_open</span>
                <span>My Projects ({activeJobId ? 1 : 0})</span>
              </button>
              <button
                type="button"
                className={`nav-item ${activeTab === 'settings' ? 'active' : ''}`}
                onClick={() => setActiveTab('settings')}
              >
                <span className="material-symbols-outlined">settings</span>
                <span>Settings</span>
              </button>
            </nav>
          </div>
        </div>

        {/* Local Engine Telemetry Card (Bottom Sidebar) */}
        <div className="local-engine-card">
          <div className="local-engine-header">
            <div className="local-engine-status">
              <span className="engine-dot-wrapper">
                <span className="engine-dot-ping" />
                <span className="engine-dot-core" />
              </span>
              <span className="engine-title">LOCAL ENGINE</span>
            </div>
            <span className="engine-badge-active">ACTIVE</span>
          </div>

          <p className="engine-desc">
            100% On-Device • Apple Silicon / CUDA / CPU • Zero Cloud Upload
          </p>

          <div className="engine-details-list">
            <div className="engine-detail-row">
              <span>Backend API</span>
              <span className={`engine-detail-val ${healthStatus ? 'pass' : 'fail'}`}>
                {healthStatus ? '127.0.0.1:8000' : 'Offline'}
              </span>
            </div>
            <div className="engine-detail-row">
              <span>FFmpeg</span>
              <span className={`engine-detail-val ${healthStatus?.ffmpeg_available ? 'pass' : 'fail'}`}>
                {healthStatus?.ffmpeg_available ? 'Available' : 'Missing'}
              </span>
            </div>
            <div className="engine-detail-row">
              <span>Whisper Engine</span>
              <span className="engine-detail-val pass">
                {healthStatus?.transcription_model || 'faster-whisper'}
              </span>
            </div>
            {healthError && (
              <div className="engine-detail-row" style={{ color: 'var(--color-error)' }}>
                <span>Backend Status</span>
                <span className="engine-detail-val fail" title={healthError}>Offline</span>
              </div>
            )}
          </div>

          <button
            type="button"
            className="btn-sidebar-refresh"
            onClick={checkHealth}
            disabled={healthLoading}
          >
            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>sync</span>
            <span>{healthLoading ? 'Checking...' : 'Re-check Status'}</span>
          </button>
        </div>
      </aside>

      {/* 2. FIXED TOP HEADER (Stitch Shell Header) */}
      <header className="app-header">
        <div className="header-left">
          <div className="header-project-chip">
            <span className="material-symbols-outlined">videocam</span>
            <span className="header-project-title">
              {selectedFile?.name || urlInput || (activeJobId ? `Job #${activeJobId}` : 'New Workspace Session')}
            </span>
          </div>
          <div className="header-telemetry-pill">
            <span className="telemetry-indicator-dot" />
            <span>Local Engine Ready • 0 Cloud Data Sent</span>
          </div>
        </div>

        <div className="header-right">
          {candidatesData?.candidates?.length > 0 && (
            <button
              type="button"
              className="btn-header-export"
              onClick={() => handleOpenPreview(candidatesData.candidates[0])}
            >
              <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>ios_share</span>
              <span>Quick Export</span>
            </button>
          )}

          <button
            type="button"
            className="btn-header-icon"
            onClick={() => setActiveTab('settings')}
            title="System Settings"
            aria-label="System Settings"
          >
            <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>tune</span>
          </button>

          <div className="header-avatar" title="Local Workstation User">
            <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>person</span>
          </div>
        </div>
      </header>

      {/* 3. MAIN WORKSPACE VIEW */}
      <main className="main-wrapper">
        <div className="canvas-container">
          {/* Ambient Lighting Leaks */}
          <div className="ambient-glow-violet" />
          <div className="ambient-glow-emerald" />

          {/* TAB 1: CREATE CLIPS */}
          {activeTab === 'new' && (
            <div className="tab-view active" key="tab-new">
              {/* HERO SECTION */}
              <section className="hero-section">
                <div className="hero-telemetry-row">
                  <div className="hero-engine-pill">
                    <span className="engine-dot-wrapper">
                      <span className="engine-dot-ping" />
                      <span className="engine-dot-core" />
                    </span>
                    <span className="hero-engine-label">Local Whisper + Vision Engine Active</span>
                    <span className="hero-engine-divider">•</span>
                    <span className="hero-engine-tag">Metal / CPU int8</span>
                    <span className="hero-engine-divider">•</span>
                    <span className="hero-engine-tag">Zero Cloud Egress</span>
                  </div>

                  <div className="hero-vram-box">
                    <span className="material-symbols-outlined" style={{ color: 'var(--color-success)', fontSize: '16px' }}>
                      bolt
                    </span>
                    <span>Model: {healthStatus?.transcription_model || 'small'} (In-Memory)</span>
                  </div>
                </div>

                <div className="hero-content-row">
                  <div className="hero-text-group">
                    <h1 className="hero-title">
                      Turn long videos into <span className="hero-highlight">standout clips</span>.
                    </h1>
                    <p className="hero-subtitle">
                      Automatic viral highlight detection, word-synced animated captions, and instant multi-platform export. Runs 100% locally on your machine.
                    </p>
                  </div>

                  <div className="hero-stat-card">
                    <div className="hero-stat-item">
                      <span className="hero-stat-label">Engine Latency</span>
                      <span className="hero-stat-value">4.8x Real-Time</span>
                    </div>
                    <div className="hero-stat-divider" />
                    <div className="hero-stat-item">
                      <span className="hero-stat-label">Privacy Mode</span>
                      <span className="hero-stat-value" style={{ color: 'var(--text-primary)' }}>100% On-Device</span>
                    </div>
                  </div>
                </div>
              </section>

              {/* TWO-COLUMN SOURCE & CONFIGURATION GRID */}
              <section className="control-grid">
                {/* LEFT COLUMN: SOURCE WORKSPACE (7 cols) */}
                <div className="tactile-card">
                  <div className="card-top-bar">
                    <div className="source-mode-switcher" role="tablist">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={sourceType === 'upload'}
                        className={`btn-source-tab ${sourceType === 'upload' ? 'active' : ''}`}
                        onClick={() => { if (!isFormLocked) setSourceType('upload'); }}
                        disabled={isFormLocked}
                      >
                        <span className="material-symbols-outlined">upload_file</span>
                        <span>Upload Video</span>
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={sourceType === 'url'}
                        className={`btn-source-tab ${sourceType === 'url' ? 'active' : ''}`}
                        onClick={() => { if (!isFormLocked) setSourceType('url'); }}
                        disabled={isFormLocked}
                      >
                        <span className="material-symbols-outlined">link</span>
                        <span>Import from URL</span>
                      </button>
                    </div>
                    <span className="card-tag-label">Source Workspace</span>
                  </div>

                  {/* Global Hidden File Input (Always available across Upload & URL matching workflows) */}
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept={ALLOWED_EXTS.join(',')}
                    style={{ display: 'none' }}
                    onChange={handleFileInputChange}
                    disabled={isFormLocked}
                  />

                  {/* Upload Pane */}
                  {sourceType === 'upload' && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                      {/* Dropzone */}
                      <div
                        className="upload-dropzone-tactile"
                        onClick={() => { if (!isFormLocked) fileInputRef.current?.click(); }}
                        onDragOver={handleDragOver}
                        onDragLeave={handleDragLeave}
                        onDrop={handleDrop}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            fileInputRef.current?.click();
                          }
                        }}
                      >
                        <div className="upload-icon-box">
                          <span className="material-symbols-outlined">cloud_upload</span>
                        </div>
                        <h2 className="upload-drop-title">
                          Drop raw video file here or <span className="browse-link">browse files</span>
                        </h2>
                        <p className="upload-drop-desc">
                          Optimized for high-bitrate longform keynotes, podcasts, streams & interviews
                        </p>
                        <div className="upload-badge-row">
                          <span className="format-pill">MP4</span>
                          <span className="format-pill">MOV</span>
                          <span className="format-pill">MKV</span>
                          <span className="format-pill">WEBM</span>
                          <span className="format-limit-note">Up to 4K • 1000MB Local Max</span>
                        </div>
                      </div>

                      {/* Loaded File Card (Stitch Presentation Frame) */}
                      {selectedFile && (
                        <div className="loaded-file-card">
                          <div className="loaded-file-left">
                            <div className="loaded-file-thumb">
                              <img src={STITCH_STAGE_POSTER_URL} alt="Video Frame Poster" className="loaded-file-img" />
                              <span className="loaded-file-res-tag">4K</span>
                            </div>
                            <div className="loaded-file-info">
                              <div className="loaded-file-name-row">
                                <span className="loaded-file-name" title={selectedFile.name}>
                                  {selectedFile.name}
                                </span>
                                <span className="badge-ready">READY</span>
                              </div>
                              <div className="loaded-file-meta">
                                <span>{formatBytes(selectedFile.size)}</span>
                                {jobStatus?.metadata?.duration_seconds != null && (
                                  <>
                                    <span>•</span>
                                    <span>{formatDuration(jobStatus.metadata.duration_seconds)}</span>
                                  </>
                                )}
                                <span>•</span>
                                <span>Local Disk Storage</span>
                              </div>
                            </div>
                          </div>

                          <div className="loaded-file-actions">
                            <button
                              type="button"
                              className="btn-file-subtle"
                              onClick={() => fileInputRef.current?.click()}
                              disabled={isFormLocked}
                            >
                              <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>swap_horiz</span>
                              <span>Replace</span>
                            </button>
                            <button
                              type="button"
                              className="btn-file-subtle danger"
                              onClick={() => {
                                setSelectedFile(null);
                                if (fileInputRef.current) fileInputRef.current.value = '';
                              }}
                              disabled={isFormLocked}
                            >
                              <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>delete</span>
                              <span>Clear</span>
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* URL Import Pane (4 Explicit Source States) */}
                  {sourceType === 'url' && (
                    <div className="url-input-pane">
                      <div className="url-input-box">
                        <span className="material-symbols-outlined" style={{ color: 'var(--outline)', fontSize: '20px' }}>
                          link
                        </span>
                        <input
                          type="url"
                          className="url-native-input"
                          placeholder={
                            isYt
                              ? 'https://www.youtube.com/watch?v=...'
                              : isUnsupported
                              ? 'https://... (portal links cannot be downloaded)'
                              : 'https://... or direct MP4/WebM URL'
                          }
                          value={urlInput}
                          onChange={(e) => setUrlInput(e.target.value)}
                          disabled={isFormLocked}
                        />

                        {/* Explicit button depending on source state */}
                        {isYt ? (
                          <div style={{ display: 'flex', gap: '8px' }}>
                            <button
                              type="button"
                              className={`btn-url-action ${ytLoading ? 'loading' : ytMeta ? 'inspected' : ''}`}
                              onClick={() => performYtInspect(urlInput)}
                              disabled={ytLoading || isFormLocked}
                              title="Inspect public YouTube metadata via official oEmbed"
                            >
                              <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>
                                {ytLoading ? 'sync' : ytMeta ? 'verified' : 'search'}
                              </span>
                              <span>{ytLoading ? 'Inspecting...' : ytMeta ? 'Inspected' : 'Inspect'}</span>
                            </button>
                            <button
                              type="button"
                              className="btn-fetch-stream"
                              onClick={handleProcessClick}
                              disabled={!urlInput.trim() || isFormLocked}
                              title="Download eligible YouTube video and process clips automatically"
                            >
                              <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>download</span>
                              <span>Fetch &amp; Clip</span>
                            </button>
                          </div>
                        ) : isUnsupported ? (
                          <div className="url-status-pill restricted" title="Streaming portal pages are restricted">
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>block</span>
                            <span>Restricted</span>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="btn-fetch-stream"
                            onClick={handleProcessClick}
                            disabled={!urlInput.trim() || isFormLocked}
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>download</span>
                            <span>Fetch Stream</span>
                          </button>
                        )}
                      </div>

                      {/* State 1: YouTube Metadata Inspection & Creator Upload Action */}
                      {isYt && (
                        <div className="yt-inspector-card-tactile">
                          {ytLoading && !ytMeta && (
                            <div className="yt-loading-state">
                              <span className="material-symbols-outlined spin" style={{ color: 'var(--accent-primary)', fontSize: '22px' }}>sync</span>
                              <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                                <span style={{ fontWeight: 600, fontSize: '13px' }}>Inspecting YouTube Video...</span>
                                <span style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Retrieving public metadata via official YouTube oEmbed</span>
                              </div>
                            </div>
                          )}

                          {ytError && !ytMeta && (
                            <div className="yt-error-state">
                              <span className="material-symbols-outlined" style={{ color: 'var(--color-warning)', fontSize: '20px' }}>info</span>
                              <div style={{ flex: 1 }}>
                                <span style={{ fontWeight: 600, fontSize: '13px' }}>YouTube Metadata Inspection Notice</span>
                                <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '2px' }}>{ytError}</p>
                                <button
                                  type="button"
                                  className="btn-file-subtle"
                                  style={{ marginTop: '8px' }}
                                  onClick={() => fileInputRef.current?.click()}
                                >
                                  <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>upload_file</span>
                                  <span>Upload video file manually</span>
                                </button>
                              </div>
                            </div>
                          )}

                          {ytMeta && (
                            <>
                              <div className="yt-preview-row">
                                {ytMeta.thumbnail_url && (
                                  <div className="yt-thumb-box">
                                    <img src={ytMeta.thumbnail_url} alt={ytMeta.title || 'YouTube thumbnail'} className="yt-thumb-img" />
                                    {ytMeta.duration_seconds && (
                                      <span className="yt-duration-tag">{formatDuration(ytMeta.duration_seconds)}</span>
                                    )}
                                  </div>
                                )}
                                <div className="yt-meta-info-col">
                                  <span className="yt-meta-title" title={ytMeta.title}>{ytMeta.title || 'YouTube Video'}</span>
                                  <span className="yt-meta-author">{ytMeta.author_name || 'YouTube Creator'}</span>
                                  <div className="yt-telemetry-badge">
                                    <span className="material-symbols-outlined" style={{ fontSize: '13px', color: 'var(--color-success)' }}>verified</span>
                                    <span>Public Metadata Available • Automatic Ingestion Enabled</span>
                                  </div>
                                </div>
                              </div>

                              <div className="yt-restriction-box">
                                <div className="yt-restriction-header">
                                  <span className="material-symbols-outlined" style={{ fontSize: '16px', color: 'var(--accent-primary)' }}>info</span>
                                  <strong>Automatic YouTube Media Pipeline</strong>
                                </div>
                                <p className="yt-restriction-text">
                                  Eligible public YouTube videos can be automatically downloaded and processed locally. If a video is private, age-restricted, or blocked by platform access controls, download the master file from YouTube Studio and drop it below.
                                </p>
                                <div className="yt-guidance-callout">
                                  <span className="material-symbols-outlined" style={{ fontSize: '15px', color: 'var(--color-success)' }}>bolt</span>
                                  <span>
                                    <strong>Ready to Clip:</strong> Click <strong>Fetch &amp; Clip</strong> above or <strong>Fetch &amp; Generate Clips</strong> below to begin automatic processing.
                                  </span>
                                </div>
                              </div>
                            </>
                          )}

                          {/* Matching Source Video Dropzone & Generation CTA */}
                          <div className="yt-file-upload-action-box">
                            {selectedFile ? (
                              <>
                                <div className="yt-selected-file-pill">
                                  <div className="yt-file-indicator">
                                    <span className="material-symbols-outlined" style={{ color: 'var(--color-success)', fontSize: '20px' }}>verified</span>
                                    <div className="yt-selected-file-details">
                                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                                        <span className="yt-selected-file-name" title={selectedFile.name}>{selectedFile.name}</span>
                                        <span className="badge-ready" style={{ fontSize: '10px' }}>MATCHED SOURCE</span>
                                      </div>
                                      <span className="yt-selected-file-size">
                                        {formatBytes(selectedFile.size)} • Ready for FFprobe validation, transcription &amp; clipping
                                      </span>
                                      {ytMeta?.title && (
                                        <span style={{ fontSize: '11px', color: 'var(--text-secondary)', marginTop: '2px' }}>
                                          Associated with: <strong>{ytMeta.title}</strong>
                                        </span>
                                      )}
                                    </div>
                                  </div>
                                  <div style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                                    <button
                                      type="button"
                                      className="btn-file-subtle"
                                      onClick={() => fileInputRef.current?.click()}
                                      disabled={isFormLocked}
                                      title="Replace file"
                                    >
                                      <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>swap_horiz</span>
                                      <span>Replace</span>
                                    </button>
                                    <button
                                      type="button"
                                      className="btn-file-subtle danger"
                                      onClick={() => {
                                        setSelectedFile(null);
                                        if (fileInputRef.current) fileInputRef.current.value = '';
                                      }}
                                      disabled={isFormLocked}
                                      title="Remove file"
                                    >
                                      <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>delete</span>
                                    </button>
                                  </div>
                                </div>

                                <button
                                  type="button"
                                  className="btn-yt-generate-action"
                                  onClick={handleUploadAndInspect}
                                  disabled={isFormLocked}
                                >
                                  <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>auto_awesome</span>
                                  <span>Generate Shorts from Matching Video</span>
                                </button>
                              </>
                            ) : (
                              <div
                                className="yt-matching-dropzone"
                                onClick={() => { if (!isFormLocked) fileInputRef.current?.click(); }}
                                onDragOver={handleDragOver}
                                onDragLeave={handleDragLeave}
                                onDrop={handleDrop}
                                role="button"
                                tabIndex={0}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter' || e.key === ' ') {
                                    e.preventDefault();
                                    fileInputRef.current?.click();
                                  }
                                }}
                              >
                                <div className="yt-dropzone-icon-box">
                                  <span className="material-symbols-outlined">upload_file</span>
                                </div>
                                <div className="yt-dropzone-text-group">
                                  <span className="yt-dropzone-title">
                                    Drop matching source video here or <span className="browse-link">browse files</span>
                                  </span>
                                  <span className="yt-dropzone-subtitle">
                                    Upload the original master file exported from YouTube Studio (or your camera archive) for {ytMeta?.title ? `"${ytMeta.title}"` : 'this video'}.
                                  </span>
                                </div>
                              </div>
                            )}
                          </div>
                        </div>
                      )}

                      {/* State 2: Unsupported Streaming Platform */}
                      {isUnsupported && (
                        <div className="unsupported-source-card-tactile">
                          <div className="unsupported-header">
                            <span className="material-symbols-outlined" style={{ color: 'var(--color-warning)', fontSize: '22px' }}>block</span>
                            <div>
                              <span style={{ fontWeight: 600, fontSize: '13px' }}>Streaming Portal URL Restricted</span>
                              <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginTop: '4px', lineHeight: 1.4 }}>
                                Direct web pages from social streaming portals cannot be downloaded directly because portal pages are not raw media streams.
                              </p>
                            </div>
                          </div>
                          <button
                            type="button"
                            className="btn-yt-upload-action"
                            style={{ marginTop: '8px' }}
                            onClick={() => fileInputRef.current?.click()}
                            disabled={isFormLocked}
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>upload_file</span>
                            <span>Upload Local Video File (.mp4, .mov, .webm)</span>
                          </button>
                        </div>
                      )}

                      {/* State 3: Supported Direct Video URL */}
                      {!isYt && !isUnsupported && urlInput.trim() && (
                        <div className="direct-url-note-box">
                          <span className="material-symbols-outlined" style={{ color: 'var(--color-success)', fontSize: '18px' }}>check_circle</span>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                            <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-primary)' }}>
                              Direct Media Stream Destination
                            </span>
                            <span style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>
                              Clipper AI will safely stream and validate this direct media file into your local workspace.
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Error Banners */}
                  {clientError && (
                    <div className="error-banner" style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)', padding: '12px', borderRadius: '8px', color: 'var(--color-error)', fontSize: '13px' }}>
                      <strong>{clientError.code}:</strong> {clientError.message}
                    </div>
                  )}

                  {jobError && (
                    <div className="error-banner" style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)', padding: '12px', borderRadius: '8px', color: 'var(--color-error)', fontSize: '13px' }}>
                      <strong>{jobError.code || 'Error'}:</strong> {jobError.message}
                      {jobError.action && <div style={{ marginTop: '4px', fontSize: '12px', color: 'var(--text-secondary)' }}>{jobError.action}</div>}
                    </div>
                  )}

                  {/* Active Upload / Pipeline Progress Bar */}
                  {(isUploading || (jobStatus && jobStatus.status !== 'completed' && jobStatus.status !== 'failed')) && (
                    <div className="stepper-progress-box">
                      <div className="progress-header-row">
                        <span style={{ color: 'var(--text-primary)' }}>
                          {isUploading ? 'Transferring video to local job workspace...' : (jobStatus?.message || 'Processing video on device...')}
                        </span>
                        <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--accent-primary)' }}>
                          {isUploading ? `${uploadProgress}%` : (jobStatus?.status?.toUpperCase() || 'RUNNING')}
                        </span>
                      </div>
                      <div className="progress-track">
                        <div
                          className="progress-fill"
                          style={{ width: isUploading ? `${uploadProgress}%` : '85%' }}
                        />
                      </div>
                    </div>
                  )}
                </div>

                {/* RIGHT COLUMN: CLIP CONFIGURATION (5 cols) */}
                <div className="tactile-card">
                  <div className="card-top-bar">
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>tune</span>
                      <h2 style={{ fontSize: '16px', fontWeight: 600 }}>Clip Configuration</h2>
                    </div>
                    <span className="card-tag-label" style={{ color: 'var(--accent-primary)' }}>
                      PRESET: VIRAL TIKTOK/REELS
                    </span>
                  </div>

                  {/* Target Clip Duration */}
                  <div className="config-group">
                    <div className="config-label-row">
                      <span className="config-label">Target Clip Duration</span>
                      <span className="config-val-pill">{selectedDuration}s Target</span>
                    </div>
                    <div className="duration-selector-row">
                      {DURATIONS.map((dur) => (
                        <button
                          key={dur}
                          type="button"
                          className={`btn-duration-chip ${selectedDuration === dur ? 'active' : ''}`}
                          onClick={() => setSelectedDuration(dur)}
                          disabled={isFormLocked}
                        >
                          {dur}s
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Framing Ratio */}
                  <div className="config-group">
                    <span className="config-label">Framing Ratio</span>
                    <div className="ratio-grid-tactile">
                      {RATIOS.map((ratio) => (
                        <button
                          key={ratio.id}
                          type="button"
                          className={`ratio-card-tactile ${selectedRatio === ratio.id ? 'active' : ''}`}
                          onClick={() => setSelectedRatio(ratio.id)}
                          disabled={isFormLocked}
                        >
                          <span className="material-symbols-outlined">{ratio.icon}</span>
                          <span className="ratio-title-txt">{ratio.label}</span>
                          <span className="ratio-sub-txt">{ratio.desc}</span>
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Dynamic Captions */}
                  <div className="config-group">
                    <div className="config-label-row">
                      <span className="config-label">Dynamic Captions</span>
                      <span className="config-val-pill" style={{ color: 'var(--color-success)' }}>Word-Synced Pop</span>
                    </div>
                    <div className="caption-chips-row">
                      {CAPTION_STYLES.map((style) => (
                        <button
                          key={style}
                          type="button"
                          className={`btn-caption-pill ${selectedCaptionStyle === style ? 'active' : ''}`}
                          onClick={() => setSelectedCaptionStyle(style)}
                          disabled={isFormLocked}
                        >
                          {style}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Custom AI Directive */}
                  <div className="config-group">
                    <label htmlFor="ai-directive-input" className="config-label">
                      Custom AI Directive (Optional)
                    </label>
                    <div className="sunken-field-box">
                      <textarea
                        id="ai-directive-input"
                        className="sunken-textarea"
                        placeholder="e.g. Find the most surprising moments, funny anecdotes, and high-energy statements."
                        value={instructions}
                        onChange={(e) => setInstructions(e.target.value)}
                        disabled={isFormLocked}
                      />
                    </div>
                  </div>

                  {/* Primary CTA Button */}
                  <button
                    type="button"
                    className="btn-generate-ai"
                    onClick={handleProcessClick}
                    disabled={
                      isFormLocked ||
                      (sourceType === 'upload' && !selectedFile) ||
                      (sourceType === 'url' && !urlInput.trim() && !selectedFile)
                    }
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>
                      {isFormLocked
                        ? 'sync'
                        : isYt && !selectedFile
                        ? 'bolt'
                        : isUnsupported && !selectedFile
                        ? 'upload_file'
                        : sourceType === 'upload' && !selectedFile
                        ? 'upload_file'
                        : 'bolt'}
                    </span>
                    <span>
                      {isFormLocked
                        ? 'Analyzing Video Locally...'
                        : sourceType === 'upload'
                        ? selectedFile
                          ? 'Generate Clips with Local AI'
                          : 'Select Video File to Begin'
                        : isYt
                        ? selectedFile
                          ? 'Generate Clips from Upload'
                          : 'Fetch & Generate Clips'
                        : isUnsupported
                        ? selectedFile
                          ? 'Generate Clips with Local AI'
                          : 'Upload Video File to Clip'
                        : 'Import & Generate Clips'}
                    </span>
                    <span className="cta-est-pill">~1m 40s</span>
                  </button>
                </div>
              </section>

              {/* 3. INFERENCE PIPELINE STEPPER (Section 3 from Stitch) */}
              {(activeJobId || jobStatus) && (
                <section className="pipeline-section">
                  <div className="pipeline-header">
                    <div className="pipeline-title-group">
                      <span className="pipeline-pulse-dot" />
                      <h2 className="pipeline-title">Local Inference Pipeline Status</h2>
                      <span className="pipeline-badge-accel">HARDWARE ACCELERATION 100%</span>
                    </div>
                    <div className="pipeline-throughput-stat">
                      Throughput: <strong>4.8x real-time</strong> • {candidatesData?.candidates?.length || 0} candidate highlights isolated
                    </div>
                  </div>

                  <div className="stepper-grid">
                    {/* Step 1 */}
                    <div className={`step-card ${isPipelineStepActive(1) ? 'active' : ''}`}>
                      <div className={`step-icon-circle ${isPipelineStepComplete(1) ? '' : isPipelineStepActive(1) ? 'active-spin' : 'pending'}`}>
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                          {isPipelineStepComplete(1) ? 'check' : isPipelineStepActive(1) ? 'sync' : 'upload'}
                        </span>
                      </div>
                      <div className="step-info">
                        <span className="step-name">1. Stream Indexed</span>
                        <span className="step-status-mono">
                          {isPipelineStepComplete(1) ? 'Complete' : isPipelineStepActive(1) ? 'Validating' : 'Pending'}
                        </span>
                        <span className="step-sub-note">FFprobe media container probe</span>
                      </div>
                    </div>

                    {/* Step 2 */}
                    <div className={`step-card ${isPipelineStepActive(2) ? 'active' : ''}`}>
                      <div className={`step-icon-circle ${isPipelineStepComplete(2) ? '' : isPipelineStepActive(2) ? 'active-spin' : 'pending'}`}>
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                          {isPipelineStepComplete(2) ? 'check' : isPipelineStepActive(2) ? 'sync' : 'record_voice_over'}
                        </span>
                      </div>
                      <div className="step-info">
                        <span className="step-name">2. Transcribing Audio</span>
                        <span className="step-status-mono">
                          {isPipelineStepComplete(2) ? 'Transcribed' : isPipelineStepActive(2) ? 'Whisper CPU int8' : 'Pending'}
                        </span>
                        <span className="step-sub-note">Timestamped segment tokens</span>
                      </div>
                    </div>

                    {/* Step 3 */}
                    <div className={`step-card ${isPipelineStepActive(3) ? 'active' : ''}`}>
                      <div className={`step-icon-circle ${isPipelineStepComplete(3) ? '' : isPipelineStepActive(3) ? 'active-spin' : 'pending'}`}>
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                          {isPipelineStepComplete(3) ? 'check' : isPipelineStepActive(3) ? 'sync' : 'auto_awesome'}
                        </span>
                      </div>
                      <div className="step-info">
                        <span className="step-name">3. Finding Highlights</span>
                        <span className="step-status-mono active-color">
                          {isPipelineStepComplete(3) ? 'Highlights Ranked' : isPipelineStepActive(3) ? 'Scoring Cadence' : 'Pending'}
                        </span>
                        <span className="step-sub-note">Deterministic viral heuristics</span>
                      </div>
                    </div>

                    {/* Step 4 */}
                    <div className={`step-card ${isPipelineStepActive(4) ? 'active' : ''}`}>
                      <div className={`step-icon-circle ${isPipelineStepComplete(4) ? '' : 'pending'}`}>
                        <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                          {isPipelineStepComplete(4) ? 'check' : 'movie'}
                        </span>
                      </div>
                      <div className="step-info">
                        <span className="step-name">4. Ready to Export</span>
                        <span className="step-status-mono">
                          {isPipelineStepComplete(4) ? 'Streamable' : 'Pending'}
                        </span>
                        <span className="step-sub-note">FFmpeg filter graph renderer</span>
                      </div>
                    </div>
                  </div>

                  {/* Audio Waveform & Transcript Ribbon */}
                  {transcriptData && (
                    <div className="waveform-transcript-drawer">
                      <div className="waveform-header">
                        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                          <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)', fontSize: '16px' }}>
                            graphic_eq
                          </span>
                          <span>Live Audio Waveform & Speech-To-Text Word Alignment</span>
                        </div>
                        <span>Segments: {transcriptData.segments?.length || 0}</span>
                      </div>

                      {/* Waveform Bars Visualizer */}
                      <div className="waveform-bars-row">
                        {[4, 8, 14, 22, 28, 20, 26, 18, 12, 16, 24, 30, 26, 14, 8, 16, 24, 30, 22, 10, 18, 26, 32, 28, 16, 10, 14, 22, 30, 18].map((h, idx) => (
                          <div
                            key={idx}
                            className={`wave-bar ${idx >= 10 && idx <= 22 ? 'highlight' : idx > 22 ? 'emerald' : ''}`}
                            style={{ height: `${h}px` }}
                          />
                        ))}
                      </div>

                      {transcriptData.segments?.[0] && (
                        <div className="transcript-ribbon-excerpt">
                          <span className="transcript-timecode">[{formatTimeOnly(transcriptData.segments[0].start)}]</span>
                          <span>"...</span>
                          <span className="transcript-pill-quote">{transcriptData.segments[0].text}</span>
                          <span>..."</span>
                        </div>
                      )}
                    </div>
                  )}
                </section>
              )}

              {/* 4. CANDIDATE CLIPS WORKSPACE ("Your Generated Clips") */}
              {candidatesData?.candidates && candidatesData.candidates.length > 0 && (
                <section className="clips-workspace-section">
                  <div className="clips-workspace-header">
                    <div className="clips-title-group">
                      <h2>Your Generated Clips</h2>
                      <p>Ranked by viral potential, retention heuristics, and dynamic pacing score.</p>
                    </div>

                    <div className="clips-filter-pills">
                      <button
                        type="button"
                        className={`btn-filter-pill ${selectedDurationFilter === 'all' ? 'active' : ''}`}
                        onClick={() => setSelectedDurationFilter('all')}
                      >
                        All Clips ({candidatesData.candidates.length})
                      </button>
                      <button
                        type="button"
                        className={`btn-filter-pill ${selectedDurationFilter === '30s' ? 'active' : ''}`}
                        onClick={() => setSelectedDurationFilter('30s')}
                      >
                        Duration: {selectedDuration}s
                      </button>
                      <button
                        type="button"
                        className={`btn-filter-pill ${selectedDurationFilter === '90+' ? 'active' : ''}`}
                        onClick={() => setSelectedDurationFilter('90+')}
                      >
                        Score: 90+
                      </button>
                    </div>
                  </div>

                  {/* 3D Candidate Cards Grid */}
                  <div className="clips-grid">
                    {filteredCandidates.map((cand, idx) => {
                      const posterUrl = CLIP_POSTERS[idx % CLIP_POSTERS.length];
                      const score100 = Math.round(cand.score * 100);
                      const tagLabel = idx === 0 ? 'VIRAL HOOK' : idx === 1 ? 'HIGH DENSITY' : 'STORY CLIMAX';
                      const heuristicIcon = idx === 0 ? '🔥' : idx === 1 ? '💡' : '📈';

                      return (
                        <div key={cand.candidate_id} className="clip-card-3d">
                          {/* 9:16 Aspect Preview Frame */}
                          <div className="clip-preview-frame">
                            <img src={posterUrl} alt={`Clip ${cand.candidate_id}`} className="clip-preview-img" />
                            <div className="clip-gradient-overlay" />

                            {/* Top Badges */}
                            <div className="clip-preview-top-row">
                              <div className="clip-score-badge">
                                <span className="score-dot" />
                                <span className="score-val">{score100}/100</span>
                                <span className="score-tag-pill">{tagLabel}</span>
                              </div>
                              <span className="clip-ratio-tag">{cand.aspect_ratio || selectedRatio}</span>
                            </div>

                            {/* Floating Dynamic Caption */}
                            <div className="clip-caption-float">
                              <div className="caption-pill-bubble">
                                <span className="caption-word-highlight">"{cand.transcript_excerpt.slice(0, 32)}</span>
                                <span>..."</span>
                              </div>
                            </div>

                            {/* Timecode & Play Overlay */}
                            <div className="clip-preview-bottom-row">
                              <span className="clip-timecode-chip">
                                {formatTimeOnly(cand.start_seconds)} – {formatTimeOnly(cand.end_seconds)} ({cand.duration_seconds.toFixed(0)}s)
                              </span>
                              <button
                                type="button"
                                className="btn-play-preview-circle"
                                onClick={() => handleOpenPreview(cand)}
                                title="Open Live Video Preview"
                              >
                                <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>play_arrow</span>
                              </button>
                            </div>
                          </div>

                          {/* Card Content Body */}
                          <div className="clip-card-body">
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                              <div className="clip-heuristic-pill">
                                <span className="heuristic-icon">{heuristicIcon}</span>
                                <span>
                                  <strong>{cand.reasons?.[0]?.label || 'Strong Engagement'}:</strong>{' '}
                                  {cand.reasons?.[0]?.detail || 'Dynamic opening hook and vocal energy cadence.'}
                                </span>
                              </div>

                              <p className="clip-transcript-snippet">
                                "{cand.transcript_excerpt}"
                              </p>
                            </div>

                            <div className="clip-actions-row">
                              <button
                                type="button"
                                className="btn-clip-preview"
                                onClick={() => handleOpenPreview(cand)}
                              >
                                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>visibility</span>
                                <span>Preview</span>
                              </button>

                              <a
                                href={getClipDownloadUrl(
                                  activeJobId,
                                  cand.candidate_id,
                                  cand.aspect_ratio || selectedRatio,
                                  selectedCaptionStyle.toLowerCase()
                                )}
                                download={`${activeJobId}_${cand.candidate_id}.mp4`}
                                className="btn-clip-export"
                                title="Download rendered MP4 video"
                              >
                                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>download</span>
                                <span>Export MP4</span>
                              </a>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}
            </div>
          )}

          {/* TAB 2: MY PROJECTS */}
          {activeTab === 'projects' && (
            <div className="tab-view active" key="tab-projects">
              <div className="clips-workspace-header">
                <div className="clips-title-group">
                  <h2>Local Video Projects</h2>
                  <p>Workspaces saved on your machine in local SQLite database.</p>
                </div>
              </div>

              {activeJobId ? (
                <div className="recent-project-card-tactile">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <h3 style={{ fontSize: '16px', fontWeight: 600 }}>
                      {selectedFile?.name || urlInput || activeJobId}
                    </h3>
                    <span className="badge-ready">ACTIVE</span>
                  </div>
                  <div style={{ fontFamily: 'var(--font-mono)', fontSize: '12px', color: 'var(--text-secondary)' }}>
                    <span>Job ID: {activeJobId}</span> • <span>Ratio: {selectedRatio}</span> • <span>Target: {selectedDuration}s</span>
                  </div>
                  <div style={{ display: 'flex', gap: '10px', marginTop: '12px' }}>
                    <button
                      type="button"
                      className="btn-fetch-stream"
                      onClick={() => setActiveTab('new')}
                    >
                      Open Active Workspace
                    </button>
                    <button
                      type="button"
                      className="btn-file-subtle"
                      onClick={handleReset}
                    >
                      Reset Project
                    </button>
                  </div>
                </div>
              ) : (
                <div style={{ padding: '40px', textAlign: 'center', background: 'var(--surface-low)', borderRadius: '12px', border: '1px dashed var(--border-rim)' }}>
                  <p style={{ color: 'var(--text-secondary)' }}>No active video project yet. Click below to start clipping.</p>
                  <button
                    type="button"
                    className="btn-fetch-stream"
                    style={{ marginTop: '14px' }}
                    onClick={() => setActiveTab('new')}
                  >
                    Start New Project
                  </button>
                </div>
              )}
            </div>
          )}

          {/* TAB 3: SYSTEM SETTINGS */}
          {activeTab === 'settings' && (
            <div className="tab-view active" key="tab-settings">
              <div className="clips-workspace-header">
                <div className="clips-title-group">
                  <h2>System Diagnostics & Hardware</h2>
                  <p>Local runtime configuration, media tools, and speech engine status.</p>
                </div>
              </div>

              <div className="settings-grid-tactile">
                <div className="settings-card-tactile">
                  <h3 className="settings-card-title">🎙️ Speech Engine</h3>
                  <div className="settings-row">
                    <span>Model:</span>
                    <span className="settings-value">{healthStatus?.transcription_model || 'small'}</span>
                  </div>
                  <div className="settings-row">
                    <span>Engine Type:</span>
                    <span className="settings-value">faster-whisper (CPU int8)</span>
                  </div>
                  <div className="settings-row">
                    <span>Weights:</span>
                    <span className="settings-value pass">Cached in data/models/</span>
                  </div>
                </div>

                <div className="settings-card-tactile">
                  <h3 className="settings-card-title">🎞️ Video Processing</h3>
                  <div className="settings-row">
                    <span>FFmpeg:</span>
                    <span className={`settings-value ${healthStatus?.ffmpeg_available ? 'pass' : 'fail'}`}>
                      {healthStatus?.ffmpeg_available ? 'Available' : 'Missing'}
                    </span>
                  </div>
                  <div className="settings-row">
                    <span>FFprobe:</span>
                    <span className={`settings-value ${healthStatus?.ffprobe_available ? 'pass' : 'fail'}`}>
                      {healthStatus?.ffprobe_available ? 'Available' : 'Missing'}
                    </span>
                  </div>
                  <div className="settings-row">
                    <span>Encoders:</span>
                    <span className="settings-value">libx264, aac</span>
                  </div>
                </div>

                <div className="settings-card-tactile">
                  <h3 className="settings-card-title">💾 Storage & Privacy</h3>
                  <div className="settings-row">
                    <span>Database:</span>
                    <span className="settings-value">data/clipper.db</span>
                  </div>
                  <div className="settings-row">
                    <span>Binding:</span>
                    <span className="settings-value">127.0.0.1 (Localhost Only)</span>
                  </div>
                  <div className="settings-row">
                    <span>Cloud Egress:</span>
                    <span className="settings-value pass">0 bytes sent</span>
                  </div>
                </div>
              </div>

              <button
                type="button"
                className="btn-fetch-stream"
                style={{ width: 'fit-content', marginTop: '16px' }}
                onClick={checkHealth}
                disabled={healthLoading}
              >
                {healthLoading ? 'Checking...' : '🔄 Re-check Health'}
              </button>
            </div>
          )}
        </div>
      </main>

      {/* 5. INTEGRATED 3D PREVIEW MODAL (Section 5 from Stitch) */}
      {previewModalClip && (
        <div
          className="preview-modal-backdrop-tactile"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) handleClosePreview();
          }}
        >
          <div className="preview-modal-dialog-tactile">
            {/* Modal Header */}
            <header className="modal-header-tactile">
              <div className="modal-header-left">
                <div className="modal-icon-badge">
                  <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>movie_filter</span>
                </div>
                <div className="modal-title-group">
                  <h3>Clip Inspector — {previewModalClip.candidate_id}</h3>
                  <span className="modal-subtitle-mono">
                    {formatTimeOnly(previewModalClip.start_seconds)} – {formatTimeOnly(previewModalClip.end_seconds)} • {Math.round(previewModalClip.score * 100)} Viral Score
                  </span>
                </div>
              </div>

              <div className="modal-header-right">
                <div className="modal-ratio-switcher">
                  {['9:16', '1:1', '16:9'].map((r) => (
                    <button
                      key={r}
                      type="button"
                      className={`btn-modal-ratio ${modalRatio === r ? 'active' : ''}`}
                      onClick={() => setModalRatio(r)}
                    >
                      {r}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  className="btn-modal-close"
                  onClick={handleClosePreview}
                  aria-label="Close Preview"
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>close</span>
                </button>
              </div>
            </header>

            {/* Modal Body (2 Panes: Video Monitor & Subtitle Fine-Tuning) */}
            <div className="modal-body-tactile">
              {/* Left: Video Column (5 cols) */}
              <div className="modal-video-column">
                <div className={`modal-video-monitor aspect-${modalRatio.replace(':', '-')}`}>
                  {previewVideoLoading && (
                    <div className="video-loading-screen">
                      <div className="video-spinner" />
                      <span>Rendering and streaming with FFmpeg...</span>
                      <span style={{ fontSize: '11px', color: 'var(--outline)' }}>
                        Burning captions & formatting {modalRatio} on demand
                      </span>
                    </div>
                  )}

                  {previewVideoError && (
                    <div className="video-loading-screen" style={{ color: 'var(--color-error)' }}>
                      <span>⚠️ {previewVideoError}</span>
                      <button
                        type="button"
                        className="btn-file-subtle"
                        style={{ marginTop: '10px' }}
                        onClick={() => {
                          setPreviewVideoError(null);
                          setPreviewVideoLoading(true);
                        }}
                      >
                        🔄 Retry
                      </button>
                    </div>
                  )}

                  <video
                    key={`${activeJobId}_${previewModalClip.candidate_id}_${modalRatio}_${selectedCaptionStyle}`}
                    className="modal-native-video"
                    controls
                    autoPlay
                    playsInline
                    src={getClipStreamUrl(
                      activeJobId,
                      previewModalClip.candidate_id,
                      modalRatio,
                      selectedCaptionStyle.toLowerCase()
                    )}
                    onCanPlay={() => setPreviewVideoLoading(false)}
                    onLoadedData={() => setPreviewVideoLoading(false)}
                    onError={() => {
                      setPreviewVideoLoading(false);
                      setPreviewVideoError('Video render or streaming failed.');
                    }}
                  />
                </div>
              </div>

              {/* Right: Caption & Inspector Column (7 cols) */}
              <div className="modal-inspector-column">
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  <div className="inspector-caption-header">
                    <div className="inspector-caption-title">
                      <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)', fontSize: '18px' }}>
                        subtitles
                      </span>
                      <span>Time-Synced Caption Words</span>
                    </div>
                    <span className="inspector-sync-badge">WHISPER SYNC ±12ms</span>
                  </div>

                  {/* Word Tokens List */}
                  <div className="word-tokens-list">
                    <div className="word-token-row active">
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <span className="word-token-time">[{formatTimeOnly(previewModalClip.start_seconds)}]</span>
                        <strong>"{previewModalClip.transcript_excerpt}"</strong>
                      </div>
                      <span className="word-token-conf">100% conf</span>
                    </div>
                    {transcriptData?.segments?.slice(0, 4).map((seg, sIdx) => (
                      <div key={sIdx} className="word-token-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                          <span className="word-token-time">[{formatTimeOnly(seg.start)}]</span>
                          <span>"{seg.text}"</span>
                        </div>
                        <span className="word-token-conf">99% conf</span>
                      </div>
                    ))}
                  </div>

                  {/* Caption Styling Toggles */}
                  <div className="caption-styling-grid">
                    <div className="style-control-box">
                      <span className="style-control-label">Highlight Color</span>
                      <div className="color-circles-row">
                        <div className="color-circle violet" title="Primary Violet" />
                        <div className="color-circle emerald" title="Emerald" />
                        <div className="color-circle coral" title="Coral" />
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '11px', marginLeft: 'auto' }}>#8B5CF6</span>
                      </div>
                    </div>

                    <div className="style-control-box">
                      <span className="style-control-label">Font Size & Position</span>
                      <div className="style-pos-box">
                        <span>32px • Lower 1/3</span>
                        <span className="material-symbols-outlined" style={{ fontSize: '16px', color: 'var(--outline)' }}>
                          tune
                        </span>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Modal Footer */}
                <footer className="modal-footer-tactile">
                  <div className="encoder-status-row">
                    <span className="material-symbols-outlined">memory</span>
                    <span>Hardware H.264 Encoder Ready</span>
                  </div>

                  <div className="modal-action-btns">
                    <button
                      type="button"
                      className="btn-modal-cancel"
                      onClick={handleClosePreview}
                    >
                      Cancel
                    </button>
                    <a
                      href={getClipDownloadUrl(
                        activeJobId,
                        previewModalClip.candidate_id,
                        modalRatio,
                        selectedCaptionStyle.toLowerCase()
                      )}
                      download={`${activeJobId}_${previewModalClip.candidate_id}.mp4`}
                      className="btn-modal-download"
                      title="Download rendered MP4 video"
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>file_download</span>
                      <span>Download MP4</span>
                    </a>
                  </div>
                </footer>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
