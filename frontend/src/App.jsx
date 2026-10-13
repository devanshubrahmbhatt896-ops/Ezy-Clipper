import { useState, useEffect, useCallback, useRef } from 'react';
import {
  fetchHealth,
  uploadVideoJob,
  importVideoFromUrl,
  fetchJobStatus,
  cancelJob,
  fetchTranscript,
  fetchCandidates,
  getClipStreamUrl,
  getClipDownloadUrl,
  getClipThumbnailUrl,
  inspectYouTubeUrl,
  fetchHardwareInfo,
  fetchProjects,
  createProject,
  updateProject,
  deleteProject,
  openStorageFolder,
  fetchThumbnailStatus,
  setCustomThumbnail,
  uploadCustomThumbnail,
  resetClipThumbnail,
  regenerateClipThumbnail,
} from './lib/api';
import './App.css';

const DURATIONS = [10, 20, 30, 45, 60];
const RATIOS = [
  { id: '9:16', label: 'Vertical 9:16', desc: 'Reels / Shorts', icon: 'crop_portrait' },
  { id: '1:1', label: 'Square 1:1', desc: 'LinkedIn / Feed', icon: 'crop_square' },
  { id: '16:9', label: 'Wide 16:9', desc: 'Landscape TV', icon: 'crop_16_9' },
];
const CAPTION_STYLES = ['Clean', 'Bold', 'Minimal', 'None'];
const CLIP_PRESETS = [3, 5, 10, 15, 20];
const HARDWARE_MODES = [
  { id: 'auto', label: 'Auto (Best)' },
  { id: 'gpu', label: 'GPU (CUDA)' },
  { id: 'cpu', label: 'CPU (Safe)' },
];
const ALLOWED_EXTS = ['.mp4', '.mov', '.webm', '.mkv'];
const MAX_UPLOAD_SIZE_BYTES = 1000 * 1024 * 1024; // 1000 MB

const PIPELINE_STAGES = [
  { key: 'downloading', step: 1, label: 'Ingestion', detail: 'Downloading / importing media' },
  { key: 'validating', step: 2, label: 'Probing', detail: 'FFprobe container validation' },
  { key: 'transcribing', step: 3, label: 'Transcription', detail: 'faster-whisper time-aligned tokens' },
  { key: 'selecting', step: 4, label: 'Highlights', detail: 'Scoring viral cadence & deduplication' },
  { key: 'rendering', step: 5, label: 'Rendering', detail: 'FFmpeg crop, captions & export' },
  { key: 'generating_thumbnails', step: 6, label: 'Thumbnails', detail: 'Representative keyframe extraction' },
  { key: 'finalizing', step: 7, label: 'Finalizing', detail: 'Project asset persistence & sync' },
];

const STITCH_LOGO_URL = 'https://lh3.googleusercontent.com/aida-public/AB6AXuCnqbsBdSzpLft3YEtWt7xFgZc_ilR-tdRVNZZyvhu8aNUoA0FF9mWBWJjhFABYIXTY3Z40EOqzj-qTxrWP24AbvOYWz9oNSzhs2Qit50hDHcOIiviiSecWfI9wokEuLa8WsybZrcTxEnSszjRA1-xTB-nm2NlQnM2BhY19wN255UJMvwsqNckSvW52m1ceDbyNjyOiEaOCr31dyNythmpv9Ul1T-HdP2seqMqRPre_lZxoN0gN-dOcFQ';
const NEUTRAL_THUMBNAIL_PLACEHOLDER =
  "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='400' height='711' viewBox='0 0 400 711' fill='%230f172a'><rect width='100%' height='100%' fill='%23131722'/><rect x='10' y='10' width='380' height='691' rx='16' fill='%231b2030' stroke='%232a324b' stroke-width='2'/><circle cx='200' cy='320' r='48' fill='%23262f48'/><path d='M188 296 L224 320 L188 344 Z' fill='%2364748b'/><text x='200' y='405' fill='%2394a3b8' font-family='sans-serif' font-size='14' font-weight='600' text-anchor='middle'>Keyframe Frame</text><text x='200' y='430' fill='%2364748b' font-family='sans-serif' font-size='12' text-anchor='middle'>Extracting Real Video Frame...</text></svg>";


function formatBytes(bytes) {
  if (!bytes || bytes === 0) return '0 Bytes';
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

function getStageStepIndex(status) {
  if (status === 'downloading' || status === 'queued') return 1;
  if (status === 'validating') return 2;
  if (status === 'transcribing') return 3;
  if (status === 'selecting') return 4;
  if (status === 'rendering') return 5;
  if (status === 'generating_thumbnails') return 6;
  if (status === 'finalizing') return 7;
  if (status === 'completed') return 8;
  return 0;
}

function App() {
  // Navigation tabs
  const [activeTab, setActiveTab] = useState('new'); // 'new' | 'projects' | 'settings'

  // Settings & Configuration
  const [selectedDuration, setSelectedDuration] = useState(30);
  const [selectedRatio, setSelectedRatio] = useState('9:16');
  const [selectedCaptionStyle, setSelectedCaptionStyle] = useState('clean');
  const [instructions, setInstructions] = useState('');
  const [sourceType, setSourceType] = useState('upload'); // 'upload' | 'url'
  const [urlInput, setUrlInput] = useState('');

  // Feature 1: User-Selectable Clip Count
  const [targetClipCount, setTargetClipCount] = useState(3);
  const [isCustomClipCount, setIsCustomClipCount] = useState(false);
  const [customClipCountInput, setCustomClipCountInput] = useState('3');

  // Feature 6: Hardware Preference
  const [hardwarePreference, setHardwarePreference] = useState('auto');
  const [hardwareInfo, setHardwareInfo] = useState(null);

  // Feature 5, 8, 9: Project-First Workflow & Project Management
  const [projects, setProjects] = useState([]);
  const [activeProject, setActiveProject] = useState(null);
  const [showSelectProjectModal, setShowSelectProjectModal] = useState(false);
  const [showNewProjectModal, setShowNewProjectModal] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectHardware, setNewProjectHardware] = useState('auto');
  const [showRenameModal, setShowRenameModal] = useState(false);
  const [projectToRename, setProjectToRename] = useState(null);
  const [renameInput, setRenameInput] = useState('');
  const [showEditSettingsModal, setShowEditSettingsModal] = useState(false);
  const [projectToEdit, setProjectToEdit] = useState(null);
  const [editProjectName, setEditProjectName] = useState('');
  const [editProjectHardware, setEditProjectHardware] = useState('auto');
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [projectToDelete, setProjectToDelete] = useState(null);

  // Source URL classifications
  const isYt = isYouTubeUrl(urlInput);
  const isUnsupported = isUnsupportedPlatformUrl(urlInput);

  // YouTube Inspection
  const [ytMeta, setYtMeta] = useState(null);
  const [ytLoading, setYtLoading] = useState(false);
  const [ytError, setYtError] = useState(null);

  // File selection
  const [selectedFile, setSelectedFile] = useState(null);
  const [, setIsDragging] = useState(false);
  const [clientError, setClientError] = useState(null);
  const fileInputRef = useRef(null);

  // Processing lifecycle & Telemetry
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [activeJobId, setActiveJobId] = useState(null);
  const [jobStatus, setJobStatus] = useState(null);
  const [jobError, setJobError] = useState(null);

  // Feature 3: Job Cancellation
  const [isCancelling, setIsCancelling] = useState(false);
  const [showCancelConfirmModal, setShowCancelConfirmModal] = useState(false);

  // Elapsed Timer
  const [elapsedTimer, setElapsedTimer] = useState(0);
  const elapsedTimerRef = useRef(null);

  // Results
  const [transcriptData, setTranscriptData] = useState(null);
  const [candidatesData, setCandidatesData] = useState(null);
  const [selectedDurationFilter, setSelectedDurationFilter] = useState('all');

  // Preview Modal
  const [previewModalClip, setPreviewModalClip] = useState(null);
  const [previewVideoLoading, setPreviewVideoLoading] = useState(false);
  const [previewVideoError, setPreviewVideoError] = useState(null);
  const [modalRatio, setModalRatio] = useState('9:16');

  // Phase 22: Custom Thumbnail Editor & Explorer States
  const [thumbnailModalClip, setThumbnailModalClip] = useState(null);
  const [thumbnailTimestamp, setThumbnailTimestamp] = useState(0);
  const [thumbnailVersion, setThumbnailVersion] = useState({});
  const [thumbnailActionLoading, setThumbnailActionLoading] = useState(false);
  const [thumbnailActionSuccess, setThumbnailActionSuccess] = useState(null);
  const [thumbnailActionError, setThumbnailActionError] = useState(null);
  const [thumbnailStatus, setThumbnailStatus] = useState(null);
  const [explorerToast, setExplorerToast] = useState(null);
  const [explorerError, setExplorerError] = useState(null);
  const thumbVideoRef = useRef(null);

  // Health
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthStatus, setHealthStatus] = useState(null);
  const [healthError, setHealthError] = useState(null);

  // Switch Active Project
  const selectProject = useCallback((proj) => {
    setActiveProject(proj);
    if (proj) {
      localStorage.setItem('clipper_active_project_id', proj.project_id);
      if (proj.hardware_preference) {
        setHardwarePreference(proj.hardware_preference);
      }
    } else {
      localStorage.removeItem('clipper_active_project_id');
    }
  }, []);

  // Refresh Projects Helper
  const refreshProjects = useCallback(async () => {
    try {
      const resp = await fetchProjects();
      const list = Array.isArray(resp) ? resp : (resp?.projects || []);
      setProjects(list);
      return list;
    } catch (err) {
      console.error('Failed to refresh projects:', err);
      throw err;
    }
  }, []);

  // Refresh Hardware Info
  const refreshHardware = useCallback(async () => {
    const info = await fetchHardwareInfo();
    if (info.ok && info.data) {
      setHardwareInfo(info.data);
    }
  }, []);

  // System Health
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
    refreshHardware();
  }, [refreshHardware]);

  // Initial Load: Health, Hardware & Projects
  useEffect(() => {
    let active = true;
    checkHealth();
    refreshHardware();

    fetchProjects()
      .then((pList) => {
        if (!active) return;
        const safeList = Array.isArray(pList) ? pList : (pList?.projects || []);
        setProjects(safeList);
        const savedProjectId = localStorage.getItem('clipper_active_project_id');
        const matched = savedProjectId ? safeList.find((p) => p.project_id === savedProjectId) : null;
        if (matched) {
          selectProject(matched);
        } else if (safeList.length > 0) {
          selectProject(safeList[0]);
        }
      })
      .catch((err) => {
        if (!active) return;
        console.error('Initial load of projects failed:', err);
        setClientError({
          code: err.code || 'PROJECTS_LOAD_FAILED',
          message: err.message || 'Failed to load projects.',
          action: 'Ensure the Clipper AI backend is running on 127.0.0.1:8000.',
        });
      });

    return () => {
      active = false;
    };
  }, [checkHealth, refreshHardware, selectProject]);

  // Inspect YouTube URL on debounced input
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

  // Elapsed Timer Effect
  useEffect(() => {
    const isJobActive =
      activeJobId &&
      jobStatus?.status &&
      jobStatus.status !== 'completed' &&
      jobStatus.status !== 'failed' &&
      jobStatus.status !== 'cancelled';

    if (isJobActive) {
      if (!elapsedTimerRef.current) {
        elapsedTimerRef.current = setInterval(() => {
          setElapsedTimer((prev) => prev + 1);
        }, 1000);
      }
    } else {
      if (elapsedTimerRef.current) {
        clearInterval(elapsedTimerRef.current);
        elapsedTimerRef.current = null;
      }
    }

    return () => {
      if (elapsedTimerRef.current) {
        clearInterval(elapsedTimerRef.current);
        elapsedTimerRef.current = null;
      }
    };
  }, [activeJobId, jobStatus?.status]);

  // Job Polling
  useEffect(() => {
    if (
      !activeJobId ||
      jobStatus?.status === 'completed' ||
      jobStatus?.status === 'failed' ||
      jobStatus?.status === 'cancelled'
    ) {
      return;
    }

    let isPolling = true;
    const intervalId = setInterval(async () => {
      const resp = await fetchJobStatus(activeJobId);
      if (!isPolling) return;

      if (resp.ok && resp.data) {
        setJobStatus(resp.data);
        if (resp.data.elapsed_seconds != null) {
          setElapsedTimer(Math.round(resp.data.elapsed_seconds));
        }

        if (resp.data.status === 'completed') {
          setIsCancelling(false);
          const [tResp, cResp] = await Promise.all([
            fetchTranscript(activeJobId),
            fetchCandidates(activeJobId),
          ]);
          if (tResp.ok && tResp.data) setTranscriptData(tResp.data);
          if (cResp.ok && cResp.data) setCandidatesData(cResp.data);
          refreshProjects();
        } else if (resp.data.status === 'failed') {
          setIsCancelling(false);
          setJobError(resp.data.error || { message: resp.data.message || 'Processing failed' });
        } else if (resp.data.status === 'cancelled') {
          setIsCancelling(false);
          refreshProjects();
        }
      } else if (resp.error) {
        setJobError(resp.error);
      }
    }, 1000);

    return () => {
      isPolling = false;
      clearInterval(intervalId);
    };
  }, [activeJobId, jobStatus?.status, refreshProjects]);

  // File Validation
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

  // Feature 1: Clip Count Selection Helper
  const handleClipCountPreset = (preset) => {
    setIsCustomClipCount(false);
    setTargetClipCount(preset);
    setCustomClipCountInput(String(preset));
  };

  const handleCustomClipCountChange = (e) => {
    const valStr = e.target.value;
    setCustomClipCountInput(valStr);
    const parsed = parseInt(valStr, 10);
    if (!isNaN(parsed) && parsed >= 1 && parsed <= 30) {
      setTargetClipCount(parsed);
      setClientError(null);
    } else if (!isNaN(parsed) && (parsed < 1 || parsed > 30)) {
      setClientError({
        code: 'INVALID_CLIP_COUNT',
        message: 'Clip count must be between 1 and 30 clips per job.',
      });
    }
  };

  // Job Submission Execution
  const executeUploadJob = async (proj) => {
    if (!selectedFile || isUploading) return;

    setIsUploading(true);
    setUploadProgress(0);
    setJobStatus(null);
    setTranscriptData(null);
    setCandidatesData(null);
    setJobError(null);
    setClientError(null);
    setElapsedTimer(0);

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
        projectId: proj.project_id,
        targetClipCount: targetClipCount,
        hardwarePreference: hardwarePreference,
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

  const executeUrlJob = async (proj) => {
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

    if (isUnsupportedPlatformUrl(trimmedUrl) && !isYouTubeUrl(trimmedUrl)) {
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
    setElapsedTimer(0);

    try {
      const resp = await importVideoFromUrl({
        url: trimmedUrl,
        durations: [selectedDuration],
        aspectRatio: selectedRatio,
        captionStyle: selectedCaptionStyle,
        instructions,
        projectId: proj.project_id,
        targetClipCount: targetClipCount,
        hardwarePreference: hardwarePreference,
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

  // Feature 9: Require Project Before Clipping
  const handleProcessClick = () => {
    let proj = activeProject;
    if (!proj) {
      if (Array.isArray(projects) && projects.length > 0) {
        proj = projects[0];
        selectProject(proj);
      } else {
        setShowSelectProjectModal(true);
        return;
      }
    }

    if (sourceType === 'upload') {
      executeUploadJob(proj);
    } else if (isYouTubeUrl(urlInput)) {
      if (selectedFile) {
        executeUploadJob(proj);
      } else {
        executeUrlJob(proj);
      }
    } else if (isUnsupportedPlatformUrl(urlInput)) {
      if (selectedFile) {
        executeUploadJob(proj);
      } else {
        fileInputRef.current?.click();
      }
    } else {
      executeUrlJob(proj);
    }
  };

  // Feature 3: Job Cancellation
  const handleRequestCancel = () => {
    setShowCancelConfirmModal(true);
  };

  const handleConfirmCancel = async () => {
    setShowCancelConfirmModal(false);
    if (!activeJobId) return;

    setIsCancelling(true);
    try {
      const res = await cancelJob(activeJobId);
      if (!res.ok) {
        setJobError({
          code: res.error?.code || 'CANCEL_FAILED',
          message: res.error?.message || 'Could not cancel job.',
        });
        setIsCancelling(false);
      }
    } catch (err) {
      setJobError({
        code: 'NETWORK_ERROR',
        message: err.message || 'Network error while attempting cancellation.',
      });
      setIsCancelling(false);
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
    setIsCancelling(false);
    setUploadProgress(0);
    setElapsedTimer(0);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  // Project Management Actions (Feature 5)
  const handleCreateProjectSubmit = async (e) => {
    e?.preventDefault();
    const cleanName = newProjectName.trim();
    if (!cleanName) return;

    try {
      const created = await createProject({
        name: cleanName,
        hardwarePreference: newProjectHardware,
        defaultDuration: selectedDuration,
        defaultAspectRatio: selectedRatio,
        defaultCaptionStyle: selectedCaptionStyle,
      });
      const updated = await refreshProjects();
      const target = Array.isArray(updated)
        ? (updated.find((p) => p.project_id === created.project_id) || created)
        : created;
      selectProject(target);
      setShowNewProjectModal(false);
      setShowSelectProjectModal(false);
      setNewProjectName('');
    } catch (err) {
      alert(`Failed to create project: ${err.message || 'Unknown error'}`);
    }
  };

  const handleRenameSubmit = async (e) => {
    e?.preventDefault();
    const cleanName = renameInput.trim();
    if (!projectToRename || !cleanName) return;

    try {
      const updated = await updateProject(projectToRename.project_id, { name: cleanName });
      const updatedList = await refreshProjects();
      if (activeProject?.project_id === projectToRename.project_id) {
        const refreshedActive = Array.isArray(updatedList)
          ? updatedList.find((p) => p.project_id === projectToRename.project_id)
          : null;
        selectProject(refreshedActive || updated);
      }
      setShowRenameModal(false);
      setProjectToRename(null);
    } catch (err) {
      alert(`Failed to rename project: ${err.message || 'Unknown error'}`);
    }
  };

  const handleEditSettingsSubmit = async (e) => {
    e?.preventDefault();
    if (!projectToEdit) return;

    try {
      const updated = await updateProject(projectToEdit.project_id, {
        name: editProjectName.trim(),
        hardwarePreference: editProjectHardware,
      });
      const updatedList = await refreshProjects();
      if (activeProject?.project_id === projectToEdit.project_id) {
        const refreshedActive = Array.isArray(updatedList)
          ? updatedList.find((p) => p.project_id === projectToEdit.project_id)
          : null;
        selectProject(refreshedActive || updated);
      }
      setShowEditSettingsModal(false);
      setProjectToEdit(null);
    } catch (err) {
      alert(`Failed to update project settings: ${err.message || 'Unknown error'}`);
    }
  };

  const handleDeleteSubmit = async () => {
    if (!projectToDelete) return;

    try {
      await deleteProject(projectToDelete.project_id);
      const remaining = await refreshProjects();
      if (activeProject?.project_id === projectToDelete.project_id) {
        const next = Array.isArray(remaining) && remaining.length > 0 ? remaining[0] : null;
        selectProject(next);
      }
      setShowDeleteModal(false);
      setProjectToDelete(null);
    } catch (err) {
      alert(`Failed to delete project: ${err.message || 'Unknown error'}`);
    }
  };

  const handleOpenStorageFolder = async (targetType, projId = null, jobId = null, clipId = null) => {
    try {
      const res = await openStorageFolder({
        targetType,
        projectId: projId,
        jobId,
        clipId,
      });
      setExplorerToast(`Opened in File Explorer: ${res.path || targetType}`);
      setTimeout(() => setExplorerToast(null), 4000);
    } catch (err) {
      console.error('Failed to open storage folder:', err);
      setExplorerError({
        message: err.message || 'Unable to open directory in Windows File Explorer.',
        path: err.path || (targetType === 'downloads' ? 'Videos\\Clipper AI\\Downloaded videos' : ''),
      });
    }
  };

  const handleCopyFolderToClipboard = (pathText) => {
    if (pathText && navigator.clipboard) {
      navigator.clipboard.writeText(pathText);
      setExplorerToast('Folder path copied to clipboard!');
      setTimeout(() => setExplorerToast(null), 3000);
    }
  };

  // Thumbnail Editor Handlers (Feature B)
  const handleOpenThumbnailEditor = async (cand) => {
    setThumbnailModalClip(cand);
    const initialTime = cand.duration_seconds > 1 ? cand.duration_seconds * 0.35 : 0.5;
    setThumbnailTimestamp(initialTime);
    setThumbnailActionError(null);
    setThumbnailActionSuccess(null);
    setThumbnailActionLoading(false);
    try {
      const status = await fetchThumbnailStatus(activeJobId, cand.candidate_id);
      setThumbnailStatus(status);
      if (status.timestamp_seconds != null) {
        setThumbnailTimestamp(status.timestamp_seconds);
      }
    } catch {
      setThumbnailStatus(null);
    }
  };

  const handleCloseThumbnailEditor = () => {
    setThumbnailModalClip(null);
    setThumbnailStatus(null);
    setThumbnailActionError(null);
    setThumbnailActionSuccess(null);
  };

  const handleStepThumbnailVideo = (delta) => {
    if (thumbVideoRef.current && thumbnailModalClip) {
      const dur = thumbVideoRef.current.duration || thumbnailModalClip.duration_seconds || 60;
      const newTime = Math.max(0, Math.min(dur, (thumbVideoRef.current.currentTime || thumbnailTimestamp) + delta));
      thumbVideoRef.current.currentTime = newTime;
      setThumbnailTimestamp(newTime);
    } else {
      setThumbnailTimestamp((prev) => Math.max(0, prev + delta));
    }
  };

  const handleSaveCustomThumbnail = async () => {
    if (!thumbnailModalClip || !activeJobId) return;
    setThumbnailActionLoading('saving');
    setThumbnailActionError(null);
    setThumbnailActionSuccess(null);
    try {
      await setCustomThumbnail(
        activeJobId,
        thumbnailModalClip.candidate_id,
        thumbnailTimestamp
      );
      setThumbnailVersion((prev) => ({
        ...prev,
        [thumbnailModalClip.candidate_id]: Date.now(),
      }));
      setThumbnailStatus((prev) => ({
        ...prev,
        exists: true,
        is_custom: true,
        source_type: 'custom_frame',
        timestamp_seconds: thumbnailTimestamp,
      }));
      setThumbnailActionSuccess(`Captured and saved frame at ${thumbnailTimestamp.toFixed(2)}s as thumbnail!`);
    } catch (err) {
      setThumbnailActionError(err.message || 'Failed to save custom thumbnail.');
    } finally {
      setThumbnailActionLoading(false);
    }
  };

  const handleUploadCustomThumbnail = async (e) => {
    const file = e.target.files?.[0];
    if (!file || !thumbnailModalClip || !activeJobId) return;
    setThumbnailActionLoading('uploading');
    setThumbnailActionError(null);
    setThumbnailActionSuccess(null);
    try {
      await uploadCustomThumbnail(activeJobId, thumbnailModalClip.candidate_id, file);
      setThumbnailVersion((prev) => ({
        ...prev,
        [thumbnailModalClip.candidate_id]: Date.now(),
      }));
      setThumbnailStatus((prev) => ({
        ...prev,
        exists: true,
        is_custom: true,
        source_type: 'uploaded',
      }));
      setThumbnailActionSuccess('Uploaded image saved as custom thumbnail!');
    } catch (err) {
      setThumbnailActionError(err.message || 'Failed to upload custom thumbnail.');
    } finally {
      setThumbnailActionLoading(false);
      e.target.value = '';
    }
  };

  const handleResetThumbnail = async (candId) => {
    const cid = candId || thumbnailModalClip?.candidate_id;
    if (!cid || !activeJobId) return;
    setThumbnailActionLoading('resetting');
    setThumbnailActionError(null);
    setThumbnailActionSuccess(null);
    try {
      await resetClipThumbnail(activeJobId, cid);
      setThumbnailVersion((prev) => ({
        ...prev,
        [cid]: Date.now(),
      }));
      setThumbnailStatus((prev) => ({
        ...prev,
        exists: true,
        is_custom: false,
        source_type: 'auto',
      }));
      setThumbnailActionSuccess('Reset thumbnail to automatic keyframe.');
    } catch (err) {
      setThumbnailActionError(err.message || 'Failed to reset thumbnail.');
    } finally {
      setThumbnailActionLoading(false);
    }
  };

  const handleRegenerateThumbnail = async (candId) => {
    const cid = candId || thumbnailModalClip?.candidate_id;
    if (!cid || !activeJobId) return;
    setThumbnailActionLoading('regenerating');
    setThumbnailActionError(null);
    setThumbnailActionSuccess(null);
    try {
      await regenerateClipThumbnail(activeJobId, cid);
      setThumbnailVersion((prev) => ({
        ...prev,
        [cid]: Date.now(),
      }));
      setThumbnailActionSuccess('Regenerated clip thumbnail keyframe!');
    } catch (err) {
      setThumbnailActionError(err.message || 'Failed to regenerate thumbnail.');
    } finally {
      setThumbnailActionLoading(false);
    }
  };

  // Preview Modal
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

  const isJobRunning = Boolean(
    activeJobId &&
      jobStatus?.status &&
      jobStatus.status !== 'completed' &&
      jobStatus.status !== 'failed' &&
      jobStatus.status !== 'cancelled'
  );

  const isFormLocked = isUploading || isCancelling || isJobRunning;

  // Filter candidates
  const filteredCandidates = (candidatesData?.candidates || []).filter((cand) => {
    if (selectedDurationFilter === 'all') return true;
    if (selectedDurationFilter === '30s') return Math.abs(cand.duration_seconds - 30) < 5;
    if (selectedDurationFilter === '90+') return cand.score >= 0.9;
    return true;
  });

  const currentStepIndex = getStageStepIndex(jobStatus?.status);

  return (
    <div className="app-container">
      {/* 1. FIXED LEFT SIDEBAR */}
      <aside className="app-sidebar" aria-label="Sidebar Navigation">
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {/* Logo & Brand Header */}
          <div className="brand-section">
            <img src={STITCH_LOGO_URL} alt="Clipper AI Logo" className="brand-logo-img" />
            <div className="brand-title-group">
              <h1>Clipper AI</h1>
              <span className="brand-version-badge">Studio v2.4 • Phase 21</span>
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
                <span>My Projects ({Array.isArray(projects) ? projects.length : 0})</span>
              </button>
              <button
                type="button"
                className={`nav-item ${activeTab === 'settings' ? 'active' : ''}`}
                onClick={() => setActiveTab('settings')}
              >
                <span className="material-symbols-outlined">settings</span>
                <span>Settings & Storage</span>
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
            100% On-Device • {hardwareInfo?.cuda_available ? 'NVIDIA CUDA Acceleration' : 'CPU Inference'} • Zero Cloud Upload
          </p>

          <div className="engine-details-list">
            <div className="engine-detail-row">
              <span>Backend API</span>
              <span className={`engine-detail-val ${healthStatus ? 'pass' : 'fail'}`}>
                {healthStatus ? '127.0.0.1:8000' : 'Offline'}
              </span>
            </div>
            <div className="engine-detail-row">
              <span>Whisper Engine</span>
              <span className="engine-detail-val pass">
                {hardwareInfo?.transcription_model || 'faster-whisper'} ({hardwareInfo?.cuda_available ? 'CUDA fp16' : 'CPU int8'})
              </span>
            </div>
            <div className="engine-detail-row">
              <span>Hardware</span>
              <span className="engine-detail-val pass">
                {hardwareInfo?.detected_device ? hardwareInfo.detected_device.split(' ')[0] : 'CPU'}
              </span>
            </div>
            <div className="engine-detail-row">
              <span>FFmpeg</span>
              <span className={`engine-detail-val ${healthStatus?.ffmpeg_available ? 'pass' : 'fail'}`}>
                {healthStatus?.ffmpeg_available ? 'Ready' : 'Missing'}
              </span>
            </div>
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

      {/* 2. FIXED TOP HEADER */}
      <header className="app-header">
        <div className="header-left">
          <div className="header-project-chip" title="Current active workspace project">
            <span className="material-symbols-outlined">folder</span>
            <span className="header-project-title">
              {activeProject ? activeProject.name : 'No Project Selected'}
            </span>
            <span className="active-project-pill" style={{ marginLeft: '4px' }}>
              {activeProject?.project_id || 'unlinked'}
            </span>
          </div>

          <div className="header-telemetry-pill">
            <span className="telemetry-indicator-dot" />
            <span>Mode: {hardwarePreference.toUpperCase()}</span>
          </div>
        </div>

        <div className="header-right">
          <button
            type="button"
            className="btn-header-export"
            onClick={() => handleOpenStorageFolder('downloads')}
            title="Open Dedicated Downloads Folder in Explorer"
          >
            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>download_for_offline</span>
            <span>Downloads Folder</span>
          </button>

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
          {/* Ambient Lighting */}
          <div className="ambient-glow-violet" />
          <div className="ambient-glow-emerald" />

          {/* TAB 1: CREATE CLIPS */}
          {activeTab === 'new' && (
            <div className="tab-view active" key="tab-new">
              {/* Feature 9: Active Project Status Bar */}
              <div className="active-project-bar">
                <div className="active-project-info">
                  <span className="active-project-pill">Active Project</span>
                  <span className="active-project-title">
                    {activeProject ? activeProject.name : 'No Project Active — Create or Select Below'}
                  </span>
                  {activeProject && (
                    <span className="active-project-meta">
                      ID: {activeProject.project_id} • Hardware: {(activeProject.hardware_preference || 'auto').toUpperCase()}
                    </span>
                  )}
                </div>

                <div className="active-project-actions">
                  {Array.isArray(projects) && projects.length > 1 && (
                    <button
                      type="button"
                      className="btn-project-action"
                      onClick={() => setShowSelectProjectModal(true)}
                      disabled={isFormLocked}
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>swap_horiz</span>
                      <span>Switch Project</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn-project-action"
                    onClick={() => {
                      setNewProjectName('');
                      setNewProjectHardware(hardwarePreference);
                      setShowNewProjectModal(true);
                    }}
                    disabled={isFormLocked}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>add</span>
                    <span>New Project</span>
                  </button>
                  {activeProject && (
                    <button
                      type="button"
                      className="btn-project-action"
                      onClick={() => handleOpenStorageFolder('project', activeProject.project_id)}
                      title="Open project storage directory in Windows Explorer"
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>folder_open</span>
                      <span>Open Folder</span>
                    </button>
                  )}
                </div>
              </div>

              {/* HERO SECTION */}
              <section className="hero-section">
                <div className="hero-telemetry-row">
                  <div className="hero-engine-pill">
                    <span className="engine-dot-wrapper">
                      <span className="engine-dot-ping" />
                      <span className="engine-dot-core" />
                    </span>
                    <span className="hero-engine-label">Local Inference Engine</span>
                    <span className="hero-engine-divider">•</span>
                    <span className="hero-engine-tag">
                      {hardwareInfo?.cuda_available ? 'NVIDIA GPU Acceleration' : 'CPU Optimized'}
                    </span>
                    <span className="hero-engine-divider">•</span>
                    <span className="hero-engine-tag">Zero Cloud Egress</span>
                  </div>

                  <div className="hero-vram-box">
                    <span className="material-symbols-outlined" style={{ color: 'var(--color-success)', fontSize: '16px' }}>
                      bolt
                    </span>
                    <span>
                      {hardwareInfo?.detected_device || 'Intel/AMD CPU'}
                    </span>
                  </div>
                </div>

                <div className="hero-content-row">
                  <div className="hero-text-group">
                    <h1 className="hero-title">
                      Turn long videos into <span className="hero-highlight">standout clips</span>.
                    </h1>
                    <p className="hero-subtitle">
                      Automatic highlight detection, word-synced animated captions, and multi-format MP4 export. Runs 100% locally on your machine.
                    </p>
                  </div>

                  <div className="hero-stat-card">
                    <div className="hero-stat-item">
                      <span className="hero-stat-label">Throughput</span>
                      <span className="hero-stat-value">
                        {hardwareInfo?.cuda_available ? '4.8x Real-Time' : '1.8x Real-Time'}
                      </span>
                    </div>
                    <div className="hero-stat-divider" />
                    <div className="hero-stat-item">
                      <span className="hero-stat-label">Privacy Mode</span>
                      <span className="hero-stat-value" style={{ color: 'var(--color-success-dim)' }}>
                        100% On-Device
                      </span>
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

                    <span className="card-tag-label">
                      MAX 1000MB • LOCAL STORAGE
                    </span>
                  </div>

                  {/* Upload Dropzone */}
                  {sourceType === 'upload' && (
                    <div
                      className={`upload-dropzone-tactile ${selectedFile ? 'has-file' : ''}`}
                      onDragOver={handleDragOver}
                      onDragLeave={handleDragLeave}
                      onDrop={handleDrop}
                      onClick={() => !isFormLocked && fileInputRef.current?.click()}
                    >
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept=".mp4,.mov,.webm,.mkv"
                        style={{ display: 'none' }}
                        onChange={handleFileInputChange}
                        disabled={isFormLocked}
                      />

                      {selectedFile ? (
                        <div className="dropzone-file-selected-box">
                          <span className="material-symbols-outlined" style={{ fontSize: '36px', color: 'var(--accent-primary)' }}>
                            check_circle
                          </span>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                            <span style={{ fontWeight: 600, fontSize: '15px' }}>{selectedFile.name}</span>
                            <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                              {formatBytes(selectedFile.size)} • Click or drop another file to replace
                            </span>
                          </div>
                        </div>
                      ) : (
                        <div className="dropzone-empty-box">
                          <div className="dropzone-icon-circle">
                            <span className="material-symbols-outlined" style={{ fontSize: '28px', color: 'var(--accent-primary)' }}>
                              cloud_upload
                            </span>
                          </div>
                          <span style={{ fontWeight: 600, fontSize: '15px', color: 'var(--text-primary)' }}>
                            Drop video here, or <span style={{ color: 'var(--accent-hover)', textDecoration: 'underline' }}>browse</span>
                          </span>
                          <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
                            Supports MP4, MOV, WEBM, MKV up to 1000 MB
                          </span>
                        </div>
                      )}
                    </div>
                  )}

                  {/* URL Input Form */}
                  {sourceType === 'url' && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                      <div className="sunken-field-box">
                        <span className="material-symbols-outlined" style={{ color: 'var(--outline)', fontSize: '20px' }}>
                          link
                        </span>
                        <input
                          type="url"
                          className="sunken-input"
                          placeholder="Paste YouTube video or direct MP4 URL..."
                          value={urlInput}
                          onChange={(e) => setUrlInput(e.target.value)}
                          disabled={isFormLocked}
                        />
                        {urlInput && (
                          <button
                            type="button"
                            className="btn-clear-input"
                            onClick={() => setUrlInput('')}
                            disabled={isFormLocked}
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>close</span>
                          </button>
                        )}
                      </div>

                      {/* YouTube Card Metadata */}
                      {isYt && (
                        <div className="yt-inspect-box">
                          {ytLoading && (
                            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-secondary)', fontSize: '13px' }}>
                              <span className="material-symbols-outlined spin" style={{ fontSize: '18px' }}>sync</span>
                              <span>Probing video metadata...</span>
                            </div>
                          )}

                          {ytError && (
                            <div style={{ color: 'var(--color-error)', fontSize: '13px' }}>
                              ⚠️ {ytError}
                            </div>
                          )}

                          {ytMeta && (
                            <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
                              {ytMeta.thumbnail_url && (
                                <img
                                  src={ytMeta.thumbnail_url}
                                  alt="YouTube Thumbnail"
                                  style={{ width: '80px', height: '48px', objectFit: 'cover', borderRadius: '4px' }}
                                />
                              )}
                              <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                                <span style={{ fontWeight: 600, fontSize: '13px', color: 'var(--text-primary)' }}>
                                  {ytMeta.title}
                                </span>
                                <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                                  {ytMeta.author_name || 'YouTube Creator'}
                                </span>
                              </div>
                            </div>
                          )}
                        </div>
                      )}

                      {/* Notice about centralized download */}
                      {urlInput.trim() && (
                        <div className="direct-url-note-box">
                          <span className="material-symbols-outlined" style={{ color: 'var(--color-success)', fontSize: '18px' }}>
                            save_alt
                          </span>
                          <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                            <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--text-primary)' }}>
                              Centralized Storage Ingestion
                            </span>
                            <span style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>
                              Acquired videos will be safely stored under: Videos\Clipper AI\Downloaded videos\
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Error Banners */}
                  {clientError && (
                    <div className="error-banner" style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)', padding: '12px', borderRadius: '8px', color: 'var(--color-error)', fontSize: '13px', marginTop: '12px' }}>
                      <strong>{clientError.code || 'Notice'}:</strong> {clientError.message}
                      {clientError.action && <div style={{ marginTop: '4px', fontSize: '12px', color: 'var(--text-secondary)' }}>{clientError.action}</div>}
                    </div>
                  )}

                  {jobError && (
                    <div className="error-banner" style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)', padding: '12px', borderRadius: '8px', color: 'var(--color-error)', fontSize: '13px', marginTop: '12px' }}>
                      <strong>{jobError.code || 'Job Error'}:</strong> {jobError.message}
                      {jobError.action && <div style={{ marginTop: '4px', fontSize: '12px', color: 'var(--text-secondary)' }}>{jobError.action}</div>}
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
                      PRESET: STUDIO SHORT-FORM
                    </span>
                  </div>

                  {/* Feature 1: User-Selectable Clip Count */}
                  <div className="config-group">
                    <div className="config-label-row">
                      <span className="config-label">Clips to Generate</span>
                      <span className="config-val-pill">{targetClipCount} Clips Target</span>
                    </div>
                    <div className="clip-count-grid">
                      {CLIP_PRESETS.map((preset) => (
                        <button
                          key={preset}
                          type="button"
                          className={`btn-count-chip ${!isCustomClipCount && targetClipCount === preset ? 'active' : ''}`}
                          onClick={() => handleClipCountPreset(preset)}
                          disabled={isFormLocked}
                        >
                          {preset} clips
                        </button>
                      ))}
                      <button
                        type="button"
                        className={`btn-count-chip ${isCustomClipCount ? 'active' : ''}`}
                        onClick={() => setIsCustomClipCount(true)}
                        disabled={isFormLocked}
                      >
                        Custom
                      </button>
                      {isCustomClipCount && (
                        <input
                          type="number"
                          min="1"
                          max="30"
                          className="custom-count-input"
                          value={customClipCountInput}
                          onChange={handleCustomClipCountChange}
                          disabled={isFormLocked}
                          title="Enter number of clips (1 to 30)"
                        />
                      )}
                    </div>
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

                  {/* Feature 6: Hardware Preference */}
                  <div className="config-group">
                    <div className="config-label-row">
                      <span className="config-label">Inference Hardware</span>
                      <span className="config-val-pill">{hardwarePreference.toUpperCase()}</span>
                    </div>
                    <div className="hardware-selector-row">
                      {HARDWARE_MODES.map((mode) => (
                        <button
                          key={mode.id}
                          type="button"
                          className={`btn-hardware-pill ${hardwarePreference === mode.id ? 'active' : ''}`}
                          onClick={() => setHardwarePreference(mode.id)}
                          disabled={isFormLocked}
                        >
                          <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>
                            {mode.id === 'gpu' ? 'memory' : mode.id === 'cpu' ? 'developer_board' : 'auto_mode'}
                          </span>
                          <span>{mode.label}</span>
                        </button>
                      ))}
                    </div>
                    <div className="hardware-detected-note">
                      <span className="material-symbols-outlined" style={{ fontSize: '13px', color: hardwarePreference === 'gpu' && !hardwareInfo?.cuda_available ? 'var(--color-danger, #ef4444)' : hardwareInfo?.cuda_available ? 'var(--color-success)' : 'var(--outline)' }}>
                        {hardwarePreference === 'gpu' && !hardwareInfo?.cuda_available ? 'warning' : hardwareInfo?.cuda_available ? 'check_circle' : 'info'}
                      </span>
                      <span>
                        {hardwarePreference === 'gpu' && !hardwareInfo?.cuda_available
                          ? 'CUDA runtime (cublas64_12.dll) not detected. Explicit GPU selection will fail; use CPU or Auto.'
                          : hardwareInfo?.cuda_available
                          ? `GPU Available: ${hardwareInfo.detected_device} (CTranslate2 float16)`
                          : 'CPU int8 mode active (safe & reliable on all Windows hardware).'}
                      </span>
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
                      {isFormLocked ? 'sync' : 'bolt'}
                    </span>
                    <span>
                      {isFormLocked
                        ? isCancelling
                          ? 'Cancellation requested…'
                          : 'Processing on Device...'
                        : sourceType === 'upload'
                        ? selectedFile
                          ? `Generate ${targetClipCount} Clips with Local AI`
                          : 'Select Video File to Begin'
                        : isYt
                        ? `Generate ${targetClipCount} Clips from YouTube`
                        : `Import & Generate ${targetClipCount} Clips`}
                    </span>
                    <span className="cta-est-pill">
                      {targetClipCount} clips target
                    </span>
                  </button>
                </div>
              </section>

              {/* Feature 2 & 3: REALISTIC PROCESSING ETA & PIPELINE STATUS */}
              {(isUploading || activeJobId || jobStatus) && (
                <section className="eta-panel-card">
                  <div className="eta-panel-header">
                    <div className="eta-status-badge">
                      <span className="pipeline-pulse-dot" />
                      <span>
                        {isCancelling
                          ? 'Cancellation requested…'
                          : jobStatus?.status === 'cancelled'
                          ? 'Processing Cancelled'
                          : jobStatus?.status === 'completed'
                          ? 'Processing Complete'
                          : jobStatus?.status === 'failed'
                          ? 'Processing Failed'
                          : isUploading
                          ? 'Transferring media to project workspace'
                          : jobStatus?.message || 'Processing video pipeline'}
                      </span>
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                      {/* Cancel Button (Feature 3) */}
                      {isJobRunning && (
                        <button
                          type="button"
                          className="btn-cancel-job"
                          onClick={handleRequestCancel}
                          disabled={isCancelling}
                        >
                          <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>cancel</span>
                          <span>{isCancelling ? 'Cancelling…' : 'Cancel Job'}</span>
                        </button>
                      )}

                      {/* Retry Button if failed or cancelled */}
                      {(jobStatus?.status === 'failed' || jobStatus?.status === 'cancelled') && (
                        <button
                          type="button"
                          className="btn-fetch-stream"
                          onClick={handleProcessClick}
                        >
                          <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>replay</span>
                          <span>Retry Job</span>
                        </button>
                      )}

                      <button
                        type="button"
                        className="btn-file-subtle"
                        onClick={handleReset}
                      >
                        Reset
                      </button>
                    </div>
                  </div>

                  {/* ETA Metrics Row (Feature 2) */}
                  <div className="eta-metrics-row">
                    <div className="eta-metric-box">
                      <span className="eta-metric-label">Elapsed Time</span>
                      <span className="eta-metric-value">{formatTimeOnly(elapsedTimer)}</span>
                    </div>

                    <div className="eta-metric-box">
                      <span className="eta-metric-label">Estimated Remaining</span>
                      <span className="eta-metric-value" style={{ color: 'var(--accent-hover)' }}>
                        {jobStatus?.status === 'completed'
                          ? '00:00'
                          : jobStatus?.status === 'cancelled'
                          ? 'Cancelled'
                          : jobStatus?.eta_seconds != null && jobStatus.eta_seconds > 0
                          ? `~${Math.round(jobStatus.eta_seconds)}s`
                          : isJobRunning
                          ? 'Calculating estimate…'
                          : '--'}
                      </span>
                    </div>

                    <div className="eta-metric-box">
                      <span className="eta-metric-label">Clips Progress</span>
                      <span className="eta-metric-value">
                        {jobStatus?.completed_clips_count || candidatesData?.candidates?.length || 0} / {jobStatus?.target_clip_count || targetClipCount}
                      </span>
                    </div>

                    <div className="eta-metric-box">
                      <span className="eta-metric-label">Hardware Device</span>
                      <span className="eta-metric-value" style={{ fontSize: '13px', color: 'var(--color-success-dim)' }}>
                        {jobStatus?.actual_device
                          ? `${jobStatus.actual_device.split(' ')[0]} (${jobStatus.actual_compute_type || 'auto'})`
                          : hardwareInfo?.cuda_available && hardwarePreference !== 'cpu'
                          ? 'CUDA GPU'
                          : 'CPU'}
                      </span>
                    </div>

                    <div className="eta-metric-box">
                      <span className="eta-metric-label">Overall Progress</span>
                      <span className="eta-metric-value">
                        {isUploading ? `${uploadProgress}%` : `${Math.round(jobStatus?.progress_percent || 0)}%`}
                      </span>
                    </div>
                  </div>

                  {/* Overall Progress Bar */}
                  <div className="progress-track" style={{ height: '8px', background: 'var(--surface-high)' }}>
                    <div
                      className="progress-fill"
                      style={{
                        width: isUploading
                          ? `${uploadProgress}%`
                          : jobStatus?.status === 'completed'
                          ? '100%'
                          : `${Math.min(Math.round(jobStatus?.progress_percent || 0), 100)}%`,
                        background:
                          jobStatus?.status === 'cancelled'
                            ? 'var(--color-error)'
                            : jobStatus?.status === 'completed'
                            ? 'var(--color-success)'
                            : 'var(--accent-primary)',
                      }}
                    />
                  </div>

                  {/* 7 Pipeline Stages Visualizer (Feature 2) */}
                  <div className="pipeline-seven-stages">
                    {PIPELINE_STAGES.map((stg) => {
                      const isComplete = currentStepIndex > stg.step || jobStatus?.status === 'completed';
                      const isActive = currentStepIndex === stg.step && jobStatus?.status !== 'completed' && jobStatus?.status !== 'cancelled';
                      const isCancelled = jobStatus?.status === 'cancelled' && currentStepIndex === stg.step;

                      return (
                        <div
                          key={stg.key}
                          className={`pipeline-stage-cell ${isComplete ? 'completed' : ''} ${isActive ? 'active' : ''} ${isCancelled ? 'cancelled' : ''}`}
                        >
                          <span className="stage-step-num">Step {stg.step}</span>
                          <span className="stage-step-label">{stg.label}</span>
                          <span style={{ fontSize: '9px', color: 'var(--outline)' }}>
                            {isComplete ? 'Done' : isActive ? 'Running…' : isCancelled ? 'Stopped' : 'Pending'}
                          </span>
                        </div>
                      );
                    })}
                  </div>

                  {/* Explanation note when fewer clips generated (Feature 1) */}
                  {jobStatus?.status === 'completed' && (
                    <div style={{ background: 'rgba(16, 185, 129, 0.08)', border: '1px solid rgba(16, 185, 129, 0.25)', padding: '10px 14px', borderRadius: '8px', fontSize: '13px' }}>
                      <strong>Job Summary:</strong>{' '}
                      {jobStatus.completed_clips_count || candidatesData?.candidates?.length || 0} of {jobStatus.target_clip_count || targetClipCount} requested clips generated.
                      {candidatesData?.explanation && (
                        <span style={{ display: 'block', marginTop: '4px', color: 'var(--text-secondary)', fontSize: '12px' }}>
                          Note: {candidatesData.explanation}
                        </span>
                      )}
                    </div>
                  )}

                  {/* Cancelled Banner */}
                  {jobStatus?.status === 'cancelled' && (
                    <div style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)', padding: '10px 14px', borderRadius: '8px', color: 'var(--color-error)', fontSize: '13px' }}>
                      <strong>Job Cancelled:</strong> {jobStatus.cancellation_reason || 'Job execution was halted by user.'} Source media preserved.
                    </div>
                  )}
                </section>
              )}

              {/* 4. CANDIDATE CLIPS WORKSPACE */}
              {candidatesData?.candidates && candidatesData.candidates.length > 0 && (
                <section className="clips-workspace-section">
                  <div className="clips-workspace-header">
                    <div className="clips-title-group">
                      <h2>Your Generated Clips ({candidatesData.candidates.length} of {targetClipCount} Requested)</h2>
                      <p>
                        Rendered with actual keyframe thumbnails extracted from local MP4 exports.
                      </p>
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

                  {/* Feature 4: Actual Frame Thumbnails Grid */}
                  <div className="clips-grid">
                    {filteredCandidates.map((cand, idx) => {
                      const score100 = Math.round(cand.score * 100);
                      const tagLabel = idx === 0 ? 'VIRAL HOOK' : idx === 1 ? 'HIGH DENSITY' : 'KEY MOMENT';
                      const heuristicIcon = idx === 0 ? '🔥' : idx === 1 ? '💡' : '📈';
                      const actualThumbnailUrl = activeJobId
                        ? getClipThumbnailUrl(activeJobId, cand.candidate_id, thumbnailVersion[cand.candidate_id])
                        : null;

                      return (
                        <div key={cand.candidate_id} className="clip-card-3d">
                          {/* 9:16 Aspect Preview Frame */}
                          <div className="clip-preview-frame">
                            <img
                              src={actualThumbnailUrl || NEUTRAL_THUMBNAIL_PLACEHOLDER}
                              alt={`Clip ${cand.candidate_id}`}
                              className="clip-preview-img"
                              onError={(e) => {
                                e.currentTarget.onerror = null;
                                e.currentTarget.src = NEUTRAL_THUMBNAIL_PLACEHOLDER;
                              }}
                            />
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
                                <span className="caption-word-highlight">
                                  "{cand.transcript_excerpt.slice(0, 32)}
                                </span>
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
                                  <strong>{cand.reasons?.[0]?.label || 'Retention Hook'}:</strong>{' '}
                                  {cand.reasons?.[0]?.detail || 'Strong dynamic vocal energy and speech cadence.'}
                                </span>
                              </div>

                              <p className="clip-transcript-snippet">
                                "{cand.transcript_excerpt}"
                              </p>
                            </div>

                            <div className="clip-actions-row" style={{ flexWrap: 'wrap' }}>
                              <button
                                type="button"
                                className="btn-clip-preview"
                                onClick={() => handleOpenPreview(cand)}
                                title="Preview rendered video"
                              >
                                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>visibility</span>
                                <span>Preview</span>
                              </button>

                              <button
                                type="button"
                                className="btn-clip-preview"
                                onClick={() => handleOpenThumbnailEditor(cand)}
                                title="Seek video & select or upload custom thumbnail frame"
                              >
                                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>image</span>
                                <span>Edit Thumbnail</span>
                              </button>

                              <button
                                type="button"
                                className="btn-clip-preview"
                                onClick={() => handleOpenStorageFolder('clip', activeProject?.project_id, activeJobId, cand.candidate_id)}
                                title="Open this clip's directory in Windows File Explorer"
                              >
                                <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>folder_open</span>
                                <span>Open Folder</span>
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

          {/* TAB 2: MY PROJECTS (Feature 5 & 8) */}
          {activeTab === 'projects' && (
            <div className="tab-view active" key="tab-projects">
              <div className="clips-workspace-header">
                <div className="clips-title-group">
                  <h2>Local Video Projects</h2>
                  <p>Organized workspaces with project-specific media, clips, and SQLite persistence.</p>
                </div>

                <div style={{ display: 'flex', gap: '10px' }}>
                  <button
                    type="button"
                    className="btn-fetch-stream"
                    onClick={() => {
                      setNewProjectName('');
                      setNewProjectHardware(hardwarePreference);
                      setShowNewProjectModal(true);
                    }}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>add</span>
                    <span>New Project</span>
                  </button>
                  <button
                    type="button"
                    className="btn-file-subtle"
                    onClick={() => handleOpenStorageFolder('downloads')}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>folder_open</span>
                    <span>Downloads Folder</span>
                  </button>
                </div>
              </div>

              {Array.isArray(projects) && projects.length > 0 ? (
                <div className="projects-grid">
                  {projects.map((proj) => {
                    const isActive = activeProject?.project_id === proj.project_id;
                    return (
                      <div
                        key={proj.project_id}
                        className={`project-item-card ${isActive ? 'active-project-card' : ''}`}
                      >
                        <div className="project-card-header">
                          <span className="project-card-name">{proj.name}</span>
                          {isActive && <span className="badge-ready">ACTIVE</span>}
                        </div>

                        <div className="project-meta-table">
                          <div>
                            <strong>ID:</strong> <code>{proj.project_id}</code>
                          </div>
                          <div>
                            <strong>Hardware:</strong> {(proj.hardware_preference || 'auto').toUpperCase()}
                          </div>
                          <div>
                            <strong>Clips Count:</strong> {proj.clip_count || 0}
                          </div>
                          <div>
                            <strong>Created:</strong> {proj.created_at ? new Date(proj.created_at).toLocaleDateString() : '--'}
                          </div>
                          <div style={{ wordBreak: 'break-all', fontSize: '11px', color: 'var(--outline)' }}>
                            <strong>Location:</strong> {proj.folder_path || proj.project_dir || `Projects\\${proj.project_id}`}
                          </div>
                        </div>

                        <div className="project-card-actions">
                          {!isActive && (
                            <button
                              type="button"
                              className="btn-project-action"
                              onClick={() => {
                                selectProject(proj);
                                setActiveTab('new');
                              }}
                            >
                              <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>check</span>
                              <span>Set Active</span>
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn-project-action"
                            onClick={() => handleOpenStorageFolder('project', proj.project_id)}
                            title="Open project folder in Windows Explorer"
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>folder_open</span>
                            <span>Explorer</span>
                          </button>
                          <button
                            type="button"
                            className="btn-project-action"
                            onClick={() => handleOpenStorageFolder('sources', proj.project_id)}
                            title="Open project sources directory"
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>video_library</span>
                            <span>Sources</span>
                          </button>
                          <button
                            type="button"
                            className="btn-project-action"
                            onClick={() => handleOpenStorageFolder('clips', proj.project_id)}
                            title="Open project clips directory"
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>movie</span>
                            <span>Clips</span>
                          </button>
                          <button
                            type="button"
                            className="btn-project-action"
                            onClick={() => handleOpenStorageFolder('thumbnails', proj.project_id)}
                            title="Open project thumbnails directory"
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>image</span>
                            <span>Thumbs</span>
                          </button>
                          <button
                            type="button"
                            className="btn-project-action"
                            onClick={() => {
                              setProjectToRename(proj);
                              setRenameInput(proj.name);
                              setShowRenameModal(true);
                            }}
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>edit</span>
                            <span>Rename</span>
                          </button>
                          <button
                            type="button"
                            className="btn-project-action"
                            onClick={() => {
                              setProjectToEdit(proj);
                              setEditProjectName(proj.name);
                              setEditProjectHardware(proj.hardware_preference || 'auto');
                              setShowEditSettingsModal(true);
                            }}
                          >
                            <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>settings</span>
                            <span>Settings</span>
                          </button>
                          {Array.isArray(projects) && projects.length > 1 && (
                            <button
                              type="button"
                              className="btn-project-action danger"
                              onClick={() => {
                                setProjectToDelete(proj);
                                setShowDeleteModal(true);
                              }}
                            >
                              <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>delete</span>
                              <span>Delete</span>
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div style={{ padding: '40px', textAlign: 'center', background: 'var(--surface-low)', borderRadius: '12px', border: '1px dashed var(--border-rim)' }}>
                  <p style={{ color: 'var(--text-secondary)' }}>No projects found. Create your first project to get started.</p>
                  <button
                    type="button"
                    className="btn-fetch-stream"
                    style={{ marginTop: '14px' }}
                    onClick={() => {
                      setNewProjectName('My First Video');
                      setShowNewProjectModal(true);
                    }}
                  >
                    Create New Project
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
                  <p>Local runtime configuration, hardware inference capabilities, and storage paths.</p>
                </div>
              </div>

              <div className="settings-grid-tactile">
                {/* Speech Engine */}
                <div className="settings-card-tactile">
                  <h3 className="settings-card-title">🎙️ Speech Engine & Inference</h3>
                  <div className="settings-row">
                    <span>Model:</span>
                    <span className="settings-value">{hardwareInfo?.transcription_model || 'small'}</span>
                  </div>
                  <div className="settings-row">
                    <span>Engine:</span>
                    <span className="settings-value">faster-whisper (CTranslate2)</span>
                  </div>
                  <div className="settings-row">
                    <span>CUDA Acceleration:</span>
                    <span className={`settings-value ${hardwareInfo?.cuda_available ? 'pass' : 'fail'}`}>
                      {hardwareInfo?.cuda_available ? 'Enabled (float16)' : 'CPU Fallback'}
                    </span>
                  </div>
                  <div className="settings-row">
                    <span>Detected Hardware:</span>
                    <span className="settings-value pass">{hardwareInfo?.detected_device || 'CPU'}</span>
                  </div>
                </div>

                {/* Video Processing */}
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
                    <span>Thumbnails:</span>
                    <span className="settings-value pass">FFmpeg Frame Extractor (Active)</span>
                  </div>
                  <div className="settings-row">
                    <span>Max Clips Limit:</span>
                    <span className="settings-value">30 clips per job</span>
                  </div>
                </div>

                {/* Storage & Privacy */}
                <div className="settings-card-tactile">
                  <h3 className="settings-card-title">💾 Storage & Privacy</h3>
                  <div className="settings-row">
                    <span>Database:</span>
                    <span className="settings-value">data/clipper.db</span>
                  </div>
                  <div className="settings-row">
                    <span>Downloads Folder:</span>
                    <span className="settings-value">Videos\Clipper AI\Downloaded videos\</span>
                  </div>
                  <div className="settings-row">
                    <span>Projects Folder:</span>
                    <span className="settings-value">Videos\Clipper AI\Projects\</span>
                  </div>
                  <div className="settings-row">
                    <span>Cloud Egress:</span>
                    <span className="settings-value pass">0 bytes (100% Local)</span>
                  </div>
                </div>
              </div>

              <div style={{ display: 'flex', gap: '12px', marginTop: '20px' }}>
                <button
                  type="button"
                  className="btn-fetch-stream"
                  onClick={checkHealth}
                  disabled={healthLoading}
                >
                  {healthLoading ? 'Checking...' : '🔄 Re-check Hardware Diagnostics'}
                </button>
                <button
                  type="button"
                  className="btn-file-subtle"
                  onClick={() => handleOpenStorageFolder('downloads')}
                >
                  Open Downloads Folder
                </button>
                <button
                  type="button"
                  className="btn-file-subtle"
                  onClick={() => handleOpenStorageFolder('projects_root')}
                >
                  Open Projects Folder
                </button>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* 5. 3D PREVIEW MODAL */}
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

            <div className="modal-body-tactile">
              {/* Left Video Column */}
              <div className="modal-video-column">
                <div className={`modal-video-monitor aspect-${modalRatio.replace(':', '-')}`}>
                  {previewVideoLoading && (
                    <div className="video-loading-screen">
                      <div className="video-spinner" />
                      <span>Streaming MP4 with FFmpeg...</span>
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
                    poster={getClipThumbnailUrl(activeJobId, previewModalClip.candidate_id, thumbnailVersion[previewModalClip.candidate_id])}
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

              {/* Right Details Column */}
              <div className="modal-inspector-column">
                <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  <div className="inspector-caption-header">
                    <div className="inspector-caption-title">
                      <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)', fontSize: '18px' }}>
                        subtitles
                      </span>
                      <span>Time-Synced Subtitles</span>
                    </div>
                    <span className="inspector-sync-badge">WHISPER SYNC</span>
                  </div>

                  <div className="word-tokens-list">
                    <div className="word-token-row active">
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                        <span className="word-token-time">[{formatTimeOnly(previewModalClip.start_seconds)}]</span>
                        <strong>"{previewModalClip.transcript_excerpt}"</strong>
                      </div>
                      <span className="word-token-conf">100% conf</span>
                    </div>
                  </div>
                </div>

                <footer className="modal-footer-tactile">
                  <div className="encoder-status-row">
                    <span className="material-symbols-outlined">memory</span>
                    <span>H.264 Local Render Ready</span>
                  </div>

                  <div className="modal-action-btns">
                    <button
                      type="button"
                      className="btn-modal-cancel"
                      onClick={handleClosePreview}
                    >
                      Close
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

      {/* Feature 3: Job Cancellation Confirmation Modal */}
      {showCancelConfirmModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom">
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--color-error)' }}>warning</span>
              <span>Cancel Video Processing?</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              Are you sure you want to cancel the active video job?
              Any background FFmpeg or transcription processes will be stopped immediately. Source media files will be safely preserved.
            </p>
            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowCancelConfirmModal(false)}
              >
                Continue Processing
              </button>
              <button
                type="button"
                className="btn-cancel-job"
                onClick={handleConfirmCancel}
              >
                Yes, Cancel Job
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Feature 5: New Project Modal */}
      {showNewProjectModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <form className="modal-card-custom" onSubmit={handleCreateProjectSubmit}>
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>add_circle</span>
              <span>Create New Project</span>
            </h3>

            <div className="modal-field-group">
              <label className="modal-field-label">Project Name</label>
              <input
                type="text"
                className="modal-input"
                placeholder="e.g. Podcast Episode 42"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                autoFocus
                required
              />
            </div>

            <div className="modal-field-group">
              <label className="modal-field-label">Hardware Preference</label>
              <div className="hardware-selector-row">
                {HARDWARE_MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    className={`btn-hardware-pill ${newProjectHardware === m.id ? 'active' : ''}`}
                    onClick={() => setNewProjectHardware(m.id)}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowNewProjectModal(false)}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="btn-fetch-stream"
                disabled={!newProjectName.trim()}
              >
                Create Project
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Feature 9: Select or Create Project Modal (Prompt before clipping) */}
      {showSelectProjectModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom">
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>folder_special</span>
              <span>Select Project for Clipping</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>
              A project workspace is required to keep your sources, clips, and thumbnails organized locally.
            </p>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', maxHeight: '200px', overflowY: 'auto' }}>
              {Array.isArray(projects) && projects.length > 0 ? (
                projects.map((p) => (
                  <button
                    key={p.project_id}
                    type="button"
                    className={`btn-file-subtle ${activeProject?.project_id === p.project_id ? 'active' : ''}`}
                    style={{ textAlign: 'left', padding: '10px' }}
                    onClick={() => {
                      selectProject(p);
                      setShowSelectProjectModal(false);
                    }}
                  >
                    <strong>{p.name}</strong> ({p.project_id})
                  </button>
                ))
              ) : (
                <p style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>
                  No projects available. Please create one to continue.
                </p>
              )}
            </div>

            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-fetch-stream"
                onClick={() => {
                  setShowSelectProjectModal(false);
                  setNewProjectName('');
                  setShowNewProjectModal(true);
                }}
              >
                + Create New Project
              </button>
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowSelectProjectModal(false)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Rename Project Modal */}
      {showRenameModal && projectToRename && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <form className="modal-card-custom" onSubmit={handleRenameSubmit}>
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>edit</span>
              <span>Rename Project</span>
            </h3>

            <div className="modal-field-group">
              <label className="modal-field-label">New Display Name</label>
              <input
                type="text"
                className="modal-input"
                value={renameInput}
                onChange={(e) => setRenameInput(e.target.value)}
                autoFocus
                required
              />
            </div>

            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => {
                  setShowRenameModal(false);
                  setProjectToRename(null);
                }}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="btn-fetch-stream"
                disabled={!renameInput.trim()}
              >
                Save Name
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Edit Project Settings Modal */}
      {showEditSettingsModal && projectToEdit && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <form className="modal-card-custom" onSubmit={handleEditSettingsSubmit}>
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>settings</span>
              <span>Edit Project Settings</span>
            </h3>

            <div className="modal-field-group">
              <label className="modal-field-label">Project Name</label>
              <input
                type="text"
                className="modal-input"
                value={editProjectName}
                onChange={(e) => setEditProjectName(e.target.value)}
                required
              />
            </div>

            <div className="modal-field-group">
              <label className="modal-field-label">Preferred Hardware</label>
              <div className="hardware-selector-row">
                {HARDWARE_MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    className={`btn-hardware-pill ${editProjectHardware === m.id ? 'active' : ''}`}
                    onClick={() => setEditProjectHardware(m.id)}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => {
                  setShowEditSettingsModal(false);
                  setProjectToEdit(null);
                }}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="btn-fetch-stream"
              >
                Update Settings
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Delete Project Confirmation Modal */}
      {showDeleteModal && projectToDelete && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom">
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--color-error)' }}>delete_forever</span>
              <span>Delete Project "{projectToDelete.name}"?</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              This will remove the project from SQLite and safely delete its local project folder (
              <code>{projectToDelete.project_dir || projectToDelete.project_id}</code>).
              This action cannot be undone.
            </p>
            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => {
                  setShowDeleteModal(false);
                  setProjectToDelete(null);
                }}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-cancel-job"
                onClick={handleDeleteSubmit}
              >
                Confirm Delete
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 6. Custom Thumbnail Editor Modal (Feature B) */}
      {thumbnailModalClip && (
        <div
          className="preview-modal-backdrop-tactile"
          role="dialog"
          aria-modal="true"
          onClick={(e) => {
            if (e.target === e.currentTarget) handleCloseThumbnailEditor();
          }}
        >
          <div className="thumbnail-editor-dialog">
            <header className="modal-header-tactile">
              <div className="modal-header-left">
                <div className="modal-icon-badge" style={{ background: 'rgba(99, 102, 241, 0.2)' }}>
                  <span className="material-symbols-outlined" style={{ fontSize: '18px', color: 'var(--primary)' }}>image</span>
                </div>
                <div className="modal-title-group">
                  <h3>Edit Clip Thumbnail — {thumbnailModalClip.candidate_id}</h3>
                  <span className="modal-subtitle-mono">
                    Scrub video & capture exact frame • Original MP4 remains untouched
                  </span>
                </div>
              </div>

              <div className="modal-header-right">
                <button
                  type="button"
                  className="btn-modal-close"
                  onClick={handleCloseThumbnailEditor}
                  aria-label="Close Thumbnail Editor"
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>close</span>
                </button>
              </div>
            </header>

            <div className="thumbnail-editor-body">
              {/* Left Column: Video Scrubber */}
              <div className="thumbnail-video-container">
                <div className="thumbnail-preview-player-box">
                  <video
                    ref={thumbVideoRef}
                    className="thumbnail-native-video"
                    src={getClipStreamUrl(
                      activeJobId,
                      thumbnailModalClip.candidate_id,
                      thumbnailModalClip.aspect_ratio || selectedRatio,
                      selectedCaptionStyle.toLowerCase()
                    )}
                    playsInline
                    controls
                    onTimeUpdate={() => {
                      if (thumbVideoRef.current) {
                        setThumbnailTimestamp(thumbVideoRef.current.currentTime);
                      }
                    }}
                  />
                </div>

                {/* Scrubber & Controls */}
                <div className="thumbnail-scrubber-controls">
                  <div className="thumbnail-slider-row">
                    <span style={{ fontSize: '11px', color: 'var(--text-secondary)' }}>Seek:</span>
                    <input
                      type="range"
                      className="thumbnail-slider"
                      min={0}
                      max={thumbnailModalClip.duration_seconds || 60}
                      step={0.05}
                      value={thumbnailTimestamp}
                      onChange={(e) => {
                        const val = parseFloat(e.target.value);
                        setThumbnailTimestamp(val);
                        if (thumbVideoRef.current) {
                          thumbVideoRef.current.currentTime = val;
                        }
                      }}
                    />
                    <span className="thumbnail-time-badge">
                      {thumbnailTimestamp.toFixed(2)}s / {(thumbnailModalClip.duration_seconds || 0).toFixed(1)}s
                    </span>
                  </div>

                  {/* Frame stepping buttons */}
                  <div className="thumbnail-stepping-row">
                    <button
                      type="button"
                      className="btn-thumbnail-step"
                      onClick={() => handleStepThumbnailVideo(-1.0)}
                      title="Jump backward 1.0 second"
                    >
                      « -1.0s
                    </button>
                    <button
                      type="button"
                      className="btn-thumbnail-step"
                      onClick={() => handleStepThumbnailVideo(-0.1)}
                      title="Step backward 1 frame (~0.1s)"
                    >
                      ‹ -1 frame
                    </button>
                    <button
                      type="button"
                      className="btn-thumbnail-step"
                      onClick={() => {
                        if (thumbVideoRef.current) {
                          if (thumbVideoRef.current.paused) {
                            thumbVideoRef.current.play();
                          } else {
                            thumbVideoRef.current.pause();
                          }
                        }
                      }}
                      title="Play/Pause clip"
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '15px' }}>play_pause</span>
                    </button>
                    <button
                      type="button"
                      className="btn-thumbnail-step"
                      onClick={() => handleStepThumbnailVideo(0.1)}
                      title="Step forward 1 frame (~0.1s)"
                    >
                      +1 frame ›
                    </button>
                    <button
                      type="button"
                      className="btn-thumbnail-step"
                      onClick={() => handleStepThumbnailVideo(1.0)}
                      title="Jump forward 1.0 second"
                    >
                      +1.0s »
                    </button>
                  </div>
                </div>
              </div>

              {/* Right Column: Status & Actions */}
              <div className="thumbnail-sidebar-panel">
                <div className="thumbnail-status-card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <span style={{ fontSize: '13px', fontWeight: 600 }}>Current Thumbnail</span>
                    {thumbnailStatus?.is_custom ? (
                      <span className="thumbnail-badge-pill custom">🎨 CUSTOM FRAME</span>
                    ) : (
                      <span className="thumbnail-badge-pill auto">🤖 AUTO KEYFRAME</span>
                    )}
                  </div>

                  <div className="thumbnail-current-preview-box">
                    <img
                      src={getClipThumbnailUrl(activeJobId, thumbnailModalClip.candidate_id, thumbnailVersion[thumbnailModalClip.candidate_id] || 1)}
                      alt="Thumbnail preview"
                      className="thumbnail-current-preview-img"
                      onError={(e) => {
                        e.currentTarget.onerror = null;
                        e.currentTarget.src = NEUTRAL_THUMBNAIL_PLACEHOLDER;
                      }}
                    />
                  </div>

                  {thumbnailActionSuccess && (
                    <div style={{ padding: '8px 12px', background: 'rgba(34, 197, 94, 0.15)', color: '#4ADE80', borderRadius: '6px', fontSize: '12px', border: '1px solid rgba(34, 197, 94, 0.3)' }}>
                      ✓ {thumbnailActionSuccess}
                    </div>
                  )}

                  {thumbnailActionError && (
                    <div style={{ padding: '8px 12px', background: 'rgba(239, 68, 68, 0.15)', color: '#F87171', borderRadius: '6px', fontSize: '12px', border: '1px solid rgba(239, 68, 68, 0.3)' }}>
                      ⚠️ {thumbnailActionError}
                    </div>
                  )}

                  <div className="thumbnail-action-buttons">
                    <button
                      type="button"
                      className="btn-capture-frame"
                      disabled={thumbnailActionLoading === 'saving'}
                      onClick={handleSaveCustomThumbnail}
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '18px' }}>photo_camera</span>
                      <span>{thumbnailActionLoading === 'saving' ? 'Capturing...' : `Capture Frame (${thumbnailTimestamp.toFixed(2)}s)`}</span>
                    </button>

                    <label className="btn-thumbnail-secondary" style={{ cursor: 'pointer', margin: 0 }}>
                      <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>upload</span>
                      <span>{thumbnailActionLoading === 'uploading' ? 'Uploading...' : 'Upload Image (JPG/PNG)'}</span>
                      <input
                        type="file"
                        accept="image/jpeg,image/png,image/webp"
                        style={{ display: 'none' }}
                        onChange={handleUploadCustomThumbnail}
                        disabled={thumbnailActionLoading}
                      />
                    </label>

                    <button
                      type="button"
                      className="btn-thumbnail-secondary"
                      disabled={thumbnailActionLoading === 'resetting'}
                      onClick={() => handleResetThumbnail(thumbnailModalClip.candidate_id)}
                      title="Reset back to automatically detected representative frame"
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>restart_alt</span>
                      <span>{thumbnailActionLoading === 'resetting' ? 'Resetting...' : 'Reset to Auto Keyframe'}</span>
                    </button>

                    <button
                      type="button"
                      className="btn-thumbnail-secondary"
                      disabled={thumbnailActionLoading === 'regenerating'}
                      onClick={() => handleRegenerateThumbnail(thumbnailModalClip.candidate_id)}
                      title="Re-run representative keyframe extraction with black-frame avoidance"
                    >
                      <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>refresh</span>
                      <span>{thumbnailActionLoading === 'regenerating' ? 'Regenerating...' : 'Regenerate Frame'}</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Explorer Error & Clipboard Fallback Modal (Feature C) */}
      {explorerError && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom" style={{ maxWidth: '480px' }}>
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--color-warning, #f59e0b)' }}>folder_special</span>
              <span>Windows Explorer Launch Notice</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              {explorerError.message}
            </p>
            {explorerError.path && (
              <div style={{ background: 'var(--surface-lowest)', padding: '10px 14px', borderRadius: '6px', border: '1px solid var(--border-rim)', fontSize: '12px', fontFamily: 'var(--font-mono, monospace)', color: 'var(--text-primary)', wordBreak: 'break-all', margin: '8px 0' }}>
                {explorerError.path}
              </div>
            )}
            <div className="modal-btn-row">
              {explorerError.path && (
                <button
                  type="button"
                  className="btn-fetch-stream"
                  onClick={() => handleCopyFolderToClipboard(explorerError.path)}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>content_copy</span>
                  <span>Copy Path</span>
                </button>
              )}
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setExplorerError(null)}
              >
                Dismiss
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Floating Explorer Notification Toast */}
      {explorerToast && (
        <div className="explorer-toast-pill">
          <span className="material-symbols-outlined" style={{ color: 'var(--primary)', fontSize: '18px' }}>check_circle</span>
          <span>{explorerToast}</span>
        </div>
      )}
    </div>
  );
}

export default App;
