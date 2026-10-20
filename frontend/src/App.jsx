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
  getJobExportPackageUrl,
  inspectYouTubeUrl,
  fetchHardwareInfo,
  fetchSystemCapabilities,
  refreshSystemCapabilities,
  fetchProjects,
  fetchProject,
  createProject,
  updateProject,
  deleteProject,
  fetchEditorProjects,
  createEditorProject,
  openStorageFolder,
  fetchThumbnailStatus,
  setCustomThumbnail,
  uploadCustomThumbnail,
  resetClipThumbnail,
  regenerateClipThumbnail,
  updateTranscript,
  rerenderClip,
  fetchStorageStats,
  cleanupStorage,
  updateClipMetadata,
  reselectCandidates,
  importAIClipToEditor,
  startEditorRender,
  fetchEditorRenderStatus,
  fetchEditorRenders,
  cancelEditorRender,
  retryEditorRender,
  getEditorRenderDownloadUrl,
} from './lib/api';
import { TimelineTrimmer } from './components/TimelineTrimmer';
import CUDASetupModal from './components/CUDASetupModal';
import VideoEditor from './components/editor/VideoEditor';
import NavigationRail from './components/NavigationRail';
import ApplicationHeader from './components/ApplicationHeader';
import ProjectsWorkspace from './components/screens/ProjectsWorkspace';
import ClipCreationWorkspace from './components/screens/ClipCreationWorkspace';
import GenerationResultsWorkspace from './components/screens/GenerationResultsWorkspace';
import EditorWorkspace from './components/screens/EditorWorkspace';
import CaptionStudioWorkspace from './components/screens/CaptionStudioWorkspace';
import ExportSettingsWorkspace from './components/screens/ExportSettingsWorkspace';
import ProcessingWorkspace from './components/screens/ProcessingWorkspace';
import SettingsWorkspace from './components/screens/SettingsWorkspace';
import AmbientAurora from './components/aurora/AmbientAurora';
import CommandPalette from './components/aurora/CommandPalette';
import SplashOnboardingModal from './components/aurora/SplashOnboardingModal';
import './components/screens/screens.css';
import './App.css';


const DURATIONS = [10, 20, 30, 45, 60];
const RATIOS = [
  { id: '9:16', label: 'Vertical 9:16', desc: 'Reels / Shorts', icon: 'crop_portrait' },
  { id: '1:1', label: 'Square 1:1', desc: 'LinkedIn / Feed', icon: 'crop_square' },
  { id: '16:9', label: 'Wide 16:9', desc: 'Landscape TV', icon: 'crop_16_9' },
];
const CAPTION_STYLES = ['Clean', 'Bold Creator', 'Cinematic', 'Gaming', 'Minimal', 'None'];
const CLIP_PRESETS = [3, 5, 10, 15, 20];
const HARDWARE_MODES = [
  { id: 'auto', label: 'Auto (Best)' },
  { id: 'gpu', label: 'GPU (CUDA)' },
  { id: 'cpu', label: 'CPU (Safe)' },
];
const ALLOWED_EXTS = ['.mp4', '.mov', '.webm', '.mkv'];

const PIPELINE_STAGES = [
  { key: 'downloading', step: 1, label: 'Ingestion', detail: 'Downloading / importing media' },
  { key: 'validating', step: 2, label: 'Probing', detail: 'FFprobe container validation' },
  { key: 'transcribing', step: 3, label: 'Transcription', detail: 'faster-whisper time-aligned tokens' },
  { key: 'selecting', step: 4, label: 'Highlights', detail: 'Scoring viral cadence & deduplication' },
  { key: 'rendering', step: 5, label: 'Rendering', detail: 'FFmpeg crop, captions & export' },
  { key: 'generating_thumbnails', step: 6, label: 'Thumbnails', detail: 'Representative keyframe extraction' },
  { key: 'finalizing', step: 7, label: 'Finalizing', detail: 'Project asset persistence & sync' },
];

const STITCH_LOGO_URL = '/favicon.svg';
const NEUTRAL_THUMBNAIL_PLACEHOLDER =
  "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='400' height='711' viewBox='0 0 400 711' fill='%230f172a'><rect width='100%' height='100%' fill='%23131722'/><rect x='10' y='10' width='380' height='691' rx='16' fill='%231b2030' stroke='%232a324b' stroke-width='2'/><circle cx='200' cy='320' r='48' fill='%23262f48'/><path d='M188 296 L224 320 L188 344 Z' fill='%2364748b'/><text x='200' y='405' fill='%2394a3b8' font-family='sans-serif' font-size='14' font-weight='600' text-anchor='middle'>Keyframe Frame</text><text x='200' y='430' fill='%2364748b' font-family='sans-serif' font-size='12' text-anchor='middle'>Extracting Real Video Frame...</text></svg>";


function formatBytes(bytes) {
  if (!bytes || bytes === 0) return '0 Bytes';
  const k = 1024;
  const sizes = ['Bytes', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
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
  if (status === 'transcribing' || status === 'recovering' || status === 'retrying') return 3;
  if (status === 'selecting') return 4;
  if (status === 'rendering') return 5;
  if (status === 'generating_thumbnails') return 6;
  if (status === 'finalizing') return 7;
  if (status === 'completed') return 8;
  return 0;
}

function App() {
  // Navigation tabs — 6 Workspaces Architecture
  const [activeTab, setActiveTab] = useState('projects'); // 'projects' | 'create' | 'generation' | 'editor' | 'captions' | 'export'
  const [editorProjectId, setEditorProjectId] = useState(null);
  const [openingInEditor, setOpeningInEditor] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [editorRenders, setEditorRenders] = useState([]);
  const [activeEditorRender, setActiveEditorRender] = useState(null);
  const [isExportRendering, setIsExportRendering] = useState(false);

  // Aurora Glass Global Modals & Appearance State
  const [showCommandPalette, setShowCommandPalette] = useState(false);
  const [showOnboarding, setShowOnboarding] = useState(() => {
    return localStorage.getItem('ezy_clipper_onboarded') !== 'true';
  });
  const [appearanceSettings, setAppearanceSettings] = useState(() => {
    try {
      const saved = localStorage.getItem('ezy_clipper_appearance');
      return saved ? JSON.parse(saved) : { reduceMotion: false, threeDQuality: 'balanced', accentColor: '#8B7CFF' };
    } catch {
      return { reduceMotion: false, threeDQuality: 'balanced', accentColor: '#8B7CFF' };
    }
  });

  const handleUpdateAppearance = (newSettings) => {
    const safeSettings = {
      reduceMotion: Boolean(newSettings?.reduceMotion),
      threeDQuality: newSettings?.threeDQuality || 'balanced',
      accentColor: newSettings?.accentColor || '#8B7CFF',
      ...(newSettings && typeof newSettings === 'object' ? newSettings : {}),
    };
    setAppearanceSettings(safeSettings);
    try {
      localStorage.setItem('ezy_clipper_appearance', JSON.stringify(safeSettings));
    } catch (e) {
      console.warn('Could not save appearance settings:', e);
    }
  };

  const updateAppearanceSettings = handleUpdateAppearance;

  // Global Ctrl+K / Cmd+K listener
  useEffect(() => {
    const handleGlobalKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        setShowCommandPalette((prev) => !prev);
      }
    };
    window.addEventListener('keydown', handleGlobalKeyDown);
    return () => window.removeEventListener('keydown', handleGlobalKeyDown);
  }, []);

  // Settings & Configuration
  const [selectedDuration, setSelectedDuration] = useState(30);
  const [selectedRatio, setSelectedRatio] = useState('9:16');
  const [selectedCaptionStyle, setSelectedCaptionStyle] = useState('clean');
  const [smartFraming, setSmartFraming] = useState(true);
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
  const [systemCapabilities, setSystemCapabilities] = useState(null);
  const [capabilitiesLoading, setCapabilitiesLoading] = useState(false);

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
  const [activeJobId, setActiveJobId] = useState(() => {
    try {
      return new URLSearchParams(window.location.search).get('job_id') || null;
    } catch {
      return null;
    }
  });
  const [jobStatus, setJobStatus] = useState(null);
  const [jobError, setJobError] = useState(null);

  // Feature 3: Job Cancellation
  const [isCancelling, setIsCancelling] = useState(false);
  const [showCancelConfirmModal, setShowCancelConfirmModal] = useState(false);

  // Elapsed Timer
  const [elapsedTimer, setElapsedTimer] = useState(0);
  const elapsedTimerRef = useRef(null);

  // Results & Transcript
  const [transcriptData, setTranscriptData] = useState(null);
  const [candidatesData, setCandidatesData] = useState(null);
  const [selectedDurationFilter, setSelectedDurationFilter] = useState('all');

  // Phase 2: Transcript & Caption Editor States
  const [showTranscriptModal, setShowTranscriptModal] = useState(false);
  const [transcriptSearch, setTranscriptSearch] = useState('');
  const [editedSegments, setEditedSegments] = useState([]);
  const [isTranscriptDirty, setIsTranscriptDirty] = useState(false);
  const [transcriptSaveLoading, setTranscriptSaveLoading] = useState(false);
  const [transcriptSaveSuccess, setTranscriptSaveSuccess] = useState(null);
  const [transcriptSaveError, setTranscriptSaveError] = useState(null);
  const [rerenderLoading, setRerenderLoading] = useState(null);
  const [rerenderSuccess, setRerenderSuccess] = useState(null);
  const [rerenderError, setRerenderError] = useState(null);

  // Preview Modal & Trimmer
  const [previewModalClip, setPreviewModalClip] = useState(null);
  const [previewVideoLoading, setPreviewVideoLoading] = useState(false);
  const [previewVideoError, setPreviewVideoError] = useState(null);
  const [modalRatio, setModalRatio] = useState('9:16');
  const [trimRenderLoading, setTrimRenderLoading] = useState(false);
  const [trimRenderError, setTrimRenderError] = useState(null);
  const [trimRenderSuccess, setTrimRenderSuccess] = useState(null);
  const previewVideoRef = useRef(null);

  // Phase 4: Batch Export Package
  const [exportPackageLoading, setExportPackageLoading] = useState(false);
  const [exportPackageError, setExportPackageError] = useState(null);

  // Phase 5: Creator Metadata & Candidate Intelligence
  const [metaEditTitle, setMetaEditTitle] = useState('');
  const [metaEditDescription, setMetaEditDescription] = useState('');
  const [metaEditHashtags, setMetaEditHashtags] = useState('');
  const [metaEditPlatform, setMetaEditPlatform] = useState('');
  const [metaSaving, setMetaSaving] = useState(false);
  const [metaSaveSuccess, setMetaSaveSuccess] = useState(null);
  const [metaSaveError, setMetaSaveError] = useState(null);
  const [reselectLoading, setReselectLoading] = useState(false);
  const [reselectError, setReselectError] = useState(null);
  const [showReselectModal, setShowReselectModal] = useState(false);
  const [reselectCount, setReselectCount] = useState(3);

  // Phase 4: Storage Stats & Cleanup
  const [storageStats, setStorageStats] = useState(null);
  const [storageLoading, setStorageLoading] = useState(false);
  const [storageActionMsg, setStorageActionMsg] = useState(null);
  const [storageActionError, setStorageActionError] = useState(null);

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

  // Phase 6 & GPU Setup: Diagnostics & Modals
  const [showAboutModal, setShowAboutModal] = useState(false);
  const [showCUDASetupModal, setShowCUDASetupModal] = useState(false);
  const [showCleanupConfirmModal, setShowCleanupConfirmModal] = useState(false);
  const [isMetaDirty, setIsMetaDirty] = useState(false);
  const [showUnsavedTranscriptModal, setShowUnsavedTranscriptModal] = useState(false);
  const [showUnsavedMetaModal, setShowUnsavedMetaModal] = useState(false);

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

  // Refresh Hardware Info & System Capabilities
  const refreshCapabilities = useCallback(async (force = false) => {
    setCapabilitiesLoading(true);
    try {
      const res = force ? await refreshSystemCapabilities() : await fetchSystemCapabilities();
      if (res.ok && res.data) {
        setSystemCapabilities(res.data);
      }
    } catch (err) {
      console.error('Failed to load system capabilities:', err);
    } finally {
      setCapabilitiesLoading(false);
    }
  }, []);

  const refreshHardware = useCallback(async () => {
    const info = await fetchHardwareInfo();
    if (info.ok && info.data) {
      setHardwareInfo(info.data);
    }
    refreshCapabilities();
  }, [refreshCapabilities]);

  // System Health
  const checkHealth = useCallback(async () => {
    setHealthLoading(true);
    const result = await fetchHealth();
    if (result.connected && result.data) {
      setHealthStatus(result.data);
    } else {
      setHealthStatus(null);
    }
    setHealthLoading(false);
    refreshHardware();
    refreshCapabilities();
  }, [refreshHardware, refreshCapabilities]);

  // Phase 4: Storage Reporting & Cleanup Handlers
  const loadStorageStats = useCallback(async () => {
    setStorageLoading(true);
    setStorageActionError(null);
    try {
      const stats = await fetchStorageStats();
      setStorageStats(stats);
    } catch (err) {
      setStorageActionError(err?.message || 'Failed to load storage statistics.');
    } finally {
      setStorageLoading(false);
    }
  }, []);

  const handleStorageCleanupAction = useCallback(async (dryRun = false) => {
    setStorageLoading(true);
    setStorageActionError(null);
    setStorageActionMsg(null);
    try {
      const res = await cleanupStorage({ cleanTemp: true, cleanFailedJobs: false, dryRun });
      setStorageActionMsg(res?.message || 'Storage cleanup complete.');
      const stats = await fetchStorageStats();
      setStorageStats(stats);
    } catch (err) {
      setStorageActionError(err?.message || 'Failed to perform storage cleanup.');
    } finally {
      setStorageLoading(false);
    }
  }, []);

  const executeStorageCleanup = useCallback(async (dryRun = false) => {
    return await handleStorageCleanupAction(dryRun);
  }, [handleStorageCleanupAction]);

  // Initial Load: Health, Hardware & Projects
  useEffect(() => {
    let active = true;

    fetchHealth()
      .then((result) => {
        if (!active) return;
        if (result.connected && result.data) {
          setHealthStatus(result.data);
        } else {
          setHealthStatus(null);
        }
        setHealthLoading(false);
        refreshHardware();
      })
      .catch(() => {
        if (!active) return;
        setHealthStatus(null);
        setHealthLoading(false);
      });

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
          action: 'Ensure the Ezy-Clipper backend is running on 127.0.0.1:8000.',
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

  // Explicit YouTube URL Inspection Trigger
  const handleInspectYoutube = useCallback(async () => {
    const trimmed = (urlInput || '').trim();
    if (!trimmed) return;
    setYtLoading(true);
    setYtError(null);
    try {
      const meta = await inspectYouTubeUrl({ url: trimmed });
      setYtMeta(meta);
    } catch (err) {
      setYtError(err?.message || 'Could not inspect YouTube URL');
    } finally {
      setYtLoading(false);
    }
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

  // File Validation — Local disk space required for transcoding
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
        smartFraming: smartFraming,
        onProgress: (percent) => setUploadProgress(percent),
      });

      setUploadProgress(100);
      setActiveJobId(resp.job_id);
      setActiveTab('processing');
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
        smartFraming: smartFraming,
      });

      setActiveJobId(resp.job_id);
      setActiveTab('processing');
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

  // Feature: Start Clipping Trigger (Screen 2)
  const handleStartClipping = handleProcessClick;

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
        path: err.path || (targetType === 'downloads' ? 'Videos\\Ezy-Clipper\\Downloaded videos' : ''),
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
    setMetaEditTitle(cand.custom_title || cand.suggested_title || '');
    setMetaEditDescription(cand.custom_description || cand.suggested_description || '');
    setMetaEditHashtags((cand.custom_hashtags || cand.suggested_hashtags || []).join(' '));
    setMetaEditPlatform(cand.custom_target_platform || cand.target_platform || 'YouTube Shorts / TikTok / Instagram Reels');
    setMetaSaveSuccess(null);
    setMetaSaveError(null);
    setIsMetaDirty(false);
  };

  const handleClosePreview = () => {
    setPreviewModalClip(null);
    setPreviewVideoLoading(false);
    setPreviewVideoError(null);
    setMetaSaveSuccess(null);
    setMetaSaveError(null);
    setIsMetaDirty(false);
  };

  const handleRequestClosePreview = () => {
    if (isMetaDirty) {
      setShowUnsavedMetaModal(true);
    } else {
      handleClosePreview();
    }
  };

  const handleOpenInEditor = async (candOrId) => {
    if (!activeJobId || !candOrId || openingInEditor) return;
    const clipId = typeof candOrId === 'string' ? candOrId : (candOrId.candidate_id || candOrId.clip_id);
    setOpeningInEditor(true);
    // Unmount the preview modal and its HTML5 <video> player first to release any open file handles on Windows
    if (previewModalClip) {
      handleClosePreview();
    }
    try {
      const resp = await importAIClipToEditor({
        jobId: activeJobId,
        clipId: clipId,
        addToTimeline: true,
      });
      if (resp?.project) {
        setEditorProjectId(resp.project.project_id);
      }
      setActiveTab('editor');
    } catch (err) {
      alert(`Could not open clip in editor: ${err.message}`);
    } finally {
      setOpeningInEditor(false);
    }
  };

  const handleOpenProjectInEditor = useCallback(async (projId) => {
    if (!projId) return;

    if (typeof projId === 'string' && projId.startsWith('edproj_')) {
      setEditorProjectId(projId);
      setActiveTab('editor');
      return;
    }

    try {
      const clippingProj = (projects || []).find((p) => p.project_id === projId) || await fetchProject(projId);
      if (clippingProj) {
        const editorList = await fetchEditorProjects();
        const existingEditor = (editorList || []).find(
          (ep) => ep.name === clippingProj.name || ep.parent_job_id === projId
        );
        if (existingEditor) {
          setEditorProjectId(existingEditor.project_id);
          setActiveTab('editor');
          return;
        }

        const newEditorProj = await createEditorProject({
          name: clippingProj.name || 'Project Editor',
          aspectRatio: clippingProj.default_aspect_ratio || '9:16',
          parentJobId: projId,
        });

        if (newEditorProj?.project_id) {
          setEditorProjectId(newEditorProj.project_id);
          setActiveTab('editor');
          return;
        }
      }
    } catch (err) {
      console.warn('Could not bridge clipping project to editor project:', err);
    }

    setEditorProjectId(projId);
    setActiveTab('editor');
  }, [projects]);

  const handleSaveTranscriptSegments = async (updatedSegments) => {
    if (!activeJobId) return;
    setTranscriptSaveLoading(true);
    setTranscriptSaveError(null);
    try {
      await updateTranscript(activeJobId, updatedSegments);
      setEditedSegments(updatedSegments);
      setIsTranscriptDirty(false);
      setTranscriptSaveSuccess('Transcript saved successfully.');
    } catch (err) {
      setTranscriptSaveError(err.message || 'Failed to update transcript.');
    } finally {
      setTranscriptSaveLoading(false);
    }
  };

  const handleRerenderWithCaptions = async () => {
    const cand = candidatesData?.candidates?.[0];
    const clipId = cand ? (cand.candidate_id || cand.clip_id) : 'default';
    if (!activeJobId) return;
    setRerenderLoading(clipId);
    try {
      await rerenderClip(activeJobId, clipId, {
        burn_captions: true,
        caption_style: selectedCaptionStyle,
      });
    } catch (err) {
      console.error('Failed to rerender clip captions:', err);
    } finally {
      setRerenderLoading(null);
    }
  };

  const handleStartExportRender = async (exportOpts) => {
    const projId = activeProject?.project_id || editorProjectId;
    if (!projId) return;
    setIsExportRendering(true);
    try {
      const renderResp = await startEditorRender(projId, {
        aspect_ratio: exportOpts.aspectRatio,
        fps: Number(exportOpts.fps) || 30,
        quality: exportOpts.quality,
        encoder: exportOpts.encoder,
        burn_captions: exportOpts.burnCaptions,
      });
      setActiveEditorRender(renderResp);
      const list = await fetchEditorRenders(projId);
      setEditorRenders(list || []);
    } catch (err) {
      console.error('Failed to start render:', err);
    } finally {
      setIsExportRendering(false);
    }
  };

  const handleCancelExportRender = async (renderId) => {
    const projId = activeProject?.project_id || editorProjectId;
    if (!projId || !renderId) return;
    try {
      await cancelEditorRender(projId, renderId);
      const list = await fetchEditorRenders(projId);
      setEditorRenders(list || []);
      if (activeEditorRender?.render_id === renderId) {
        setActiveEditorRender(null);
      }
    } catch (err) {
      console.error('Failed to cancel render:', err);
    }
  };

  const handleRetryExportRender = async (renderId) => {
    const projId = activeProject?.project_id || editorProjectId;
    if (!projId || !renderId) return;
    try {
      await retryEditorRender(projId, renderId);
      const list = await fetchEditorRenders(projId);
      setEditorRenders(list || []);
    } catch (err) {
      console.error('Failed to retry render:', err);
    }
  };


  const handleSaveCreatorMetadata = async () => {
    if (!activeJobId || !previewModalClip) return;
    setMetaSaving(true);
    setMetaSaveSuccess(null);
    setMetaSaveError(null);
    try {
      const parsedTags = metaEditHashtags
        .split(/[\s,]+/)
        .map((t) => (t.startsWith('#') ? t : `#${t}`).trim())
        .filter((t) => t.length > 1);

      const updated = await updateClipMetadata(activeJobId, previewModalClip.candidate_id, {
        title: metaEditTitle,
        description: metaEditDescription,
        hashtags: parsedTags,
        target_platform: metaEditPlatform,
      });

      setPreviewModalClip((prev) => (prev ? { ...prev, ...updated } : prev));
      setCandidatesData((prev) => {
        if (!prev?.candidates) return prev;
        return {
          ...prev,
          candidates: prev.candidates.map((c) =>
            c.candidate_id === previewModalClip.candidate_id ? { ...c, ...updated } : c
          ),
        };
      });
      setIsMetaDirty(false);
      setMetaSaveSuccess('Creator metadata saved to manifest and clip exports!');
    } catch (err) {
      setMetaSaveError(err.message || 'Failed saving creator metadata');
    } finally {
      setMetaSaving(false);
    }
  };

  const handleReselectCandidates = async (countOverride) => {
    if (!activeJobId) return;
    const countToUse = countOverride || reselectCount || targetClipCount;
    setReselectLoading(true);
    setReselectError(null);
    try {
      const resp = await reselectCandidates(activeJobId, {
        target_clip_count: countToUse,
        durations: selectedDurations,
        instructions: instructionsPrompt,
      });
      if (resp?.candidates) {
        setCandidatesData(resp);
        setShowReselectModal(false);
      }
    } catch (err) {
      setReselectError(err.message || 'Failed re-selecting candidate clips');
    } finally {
      setReselectLoading(false);
    }
  };

  // Phase 2: Transcript & Caption Editor Handlers
  const openTranscriptEditor = useCallback(async () => {
    setShowTranscriptModal(true);
    setTranscriptSaveSuccess(null);
    setTranscriptSaveError(null);
    setRerenderSuccess(null);
    setRerenderError(null);
    let currentData = transcriptData;
    if (!currentData && activeJobId) {
      const resp = await fetchTranscript(activeJobId);
      if (resp.ok && resp.data) {
        setTranscriptData(resp.data);
        currentData = resp.data;
      }
    }
    if (currentData?.segments) {
      setEditedSegments(JSON.parse(JSON.stringify(currentData.segments)));
    } else {
      setEditedSegments([]);
    }
    setIsTranscriptDirty(false);
  }, [activeJobId, transcriptData]);

  const handleRequestCloseTranscriptModal = () => {
    if (isTranscriptDirty) {
      setShowUnsavedTranscriptModal(true);
    } else {
      setShowTranscriptModal(false);
    }
  };

  const handleSegmentTextChange = (segIdx, newText) => {
    setEditedSegments((prev) => {
      const next = [...prev];
      const target = { ...next[segIdx], text: newText };
      next[segIdx] = target;
      return next;
    });
    setIsTranscriptDirty(true);
    setTranscriptSaveSuccess(null);
  };

  const handleWordTextChange = (segIdx, wordIdx, newWordText) => {
    setEditedSegments((prev) => {
      const next = [...prev];
      const seg = { ...next[segIdx] };
      if (seg.words && seg.words[wordIdx]) {
        const words = [...seg.words];
        words[wordIdx] = { ...words[wordIdx], word: newWordText };
        seg.words = words;
        seg.text = words.map((w) => w.word).join(' ');
        next[segIdx] = seg;
      }
      return next;
    });
    setIsTranscriptDirty(true);
    setTranscriptSaveSuccess(null);
  };

  const handleSaveTranscript = async () => {
    if (!activeJobId || !editedSegments.length || transcriptSaveLoading) return;
    setTranscriptSaveLoading(true);
    setTranscriptSaveError(null);
    setTranscriptSaveSuccess(null);

    const resp = await updateTranscript(activeJobId, {
      segments: editedSegments,
      version: transcriptData?.version,
    });

    if (resp.ok && resp.data) {
      setTranscriptData(resp.data);
      setEditedSegments(JSON.parse(JSON.stringify(resp.data.segments)));
      setIsTranscriptDirty(false);
      setTranscriptSaveSuccess(`Saved successfully (Version ${resp.data.version}). Rendered clip cache refreshed.`);
    } else {
      setTranscriptSaveError(
        resp.error?.message || 'Failed to save transcript. Please check your changes.'
      );
    }
    setTranscriptSaveLoading(false);
  };

  const handleRerenderClipAction = async (clipId) => {
    if (!activeJobId || !clipId || rerenderLoading) return;
    setRerenderLoading(clipId);
    setRerenderError(null);
    setRerenderSuccess(null);

    const resp = await rerenderClip(activeJobId, clipId, {
      aspectRatio: selectedRatio,
      captionStyle: selectedCaptionStyle.toLowerCase(),
      force: true,
      smartFraming: smartFraming,
    });

    if (resp.ok && resp.data) {
      setThumbnailVersion((prev) => ({
        ...prev,
        [clipId]: Date.now(),
      }));
      setRerenderSuccess(`Clip ${clipId} re-rendered with updated captions!`);
    } else {
      setRerenderError(resp.error?.message || `Failed to re-render clip ${clipId}.`);
    }
    setRerenderLoading(null);
  };

  // Phase 4: Timeline Trimmer Handler
  const handleSaveTrim = async (newStart, newEnd) => {
    if (!activeJobId || !previewModalClip || trimRenderLoading) return;
    setTrimRenderLoading(true);
    setTrimRenderError(null);
    setTrimRenderSuccess(null);

    const cid = previewModalClip.candidate_id;
    const resp = await rerenderClip(activeJobId, cid, {
      aspectRatio: modalRatio,
      captionStyle: selectedCaptionStyle.toLowerCase(),
      force: true,
      smartFraming,
      startSeconds: newStart,
      endSeconds: newEnd,
    });

    if (resp.ok && resp.data) {
      const dur = Math.round((newEnd - newStart) * 10) / 10;
      setPreviewModalClip((prev) => (prev ? {
        ...prev,
        start_seconds: newStart,
        end_seconds: newEnd,
        duration_seconds: dur,
        is_trimmed: true,
      } : null));

      setCandidatesData((prev) => {
        if (!prev || !prev.candidates) return prev;
        return {
          ...prev,
          candidates: prev.candidates.map((c) =>
            c.candidate_id === cid
              ? { ...c, start_seconds: newStart, end_seconds: newEnd, duration_seconds: dur, is_trimmed: true }
              : c
          ),
        };
      });

      setThumbnailVersion((prev) => ({
        ...prev,
        [cid]: Date.now(),
      }));

      setTrimRenderSuccess(`Trim applied (${newStart.toFixed(1)}s – ${newEnd.toFixed(1)}s) and re-rendered successfully!`);
    } else {
      setTrimRenderError(resp.error?.message || `Failed to re-render trimmed clip ${cid}.`);
    }
    setTrimRenderLoading(false);
  };

  // Phase 4: Batch Export Package Handler
  const handleDownloadExportPackage = () => {
    if (!activeJobId || exportPackageLoading) return;
    setExportPackageLoading(true);
    setExportPackageError(null);
    try {
      const exportUrl = getJobExportPackageUrl(activeJobId);
      const link = document.createElement('a');
      link.href = exportUrl;
      link.setAttribute('download', `${activeJobId}_export_package.zip`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    } catch (err) {
      setExportPackageError(err?.message || 'Failed to initiate export package download.');
    } finally {
      setTimeout(() => setExportPackageLoading(false), 1200);
    }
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
    <div
      className="app-studio-root"
      data-3d={appearanceSettings?.threeDQuality || 'balanced'}
      data-motion={appearanceSettings?.reduceMotion ? 'reduced' : 'normal'}
      style={appearanceSettings?.accentColor ? { '--ag-violet': appearanceSettings.accentColor, '--accent-primary': appearanceSettings.accentColor } : undefined}
    >
      {/* Aurora Ambient Cinematic Background */}
      <AmbientAurora jobStatus={jobStatus} />

      {/* Main Workbench Splitter */}
      <div className="studio-workbench">
        {/* Shared Left Navigation Rail */}
        <NavigationRail
          activeTab={activeTab}
          onSelectTab={(tab) => {
            setActiveTab(tab);
            if (tab === 'export' || tab === 'settings') {
              loadStorageStats();
            }
          }}
          projectsCount={Array.isArray(projects) ? projects.length : 0}
          activeJobId={activeJobId}
          jobStatus={jobStatus}
          storageStats={storageStats}
          hardwareInfo={hardwareInfo}
          onOpenStorageCleanup={() => setShowCleanupConfirmModal(true)}
          onOpenCUDASetup={() => setShowCUDASetupModal(true)}
          activeProject={activeProject}
        />

        {/* Screen Viewport Canvas */}
        <main className="studio-stage" role="main">
          {/* Shared Header matching reference design */}
          <ApplicationHeader
            activeProject={activeProject}
            hardwareInfo={hardwareInfo}
            onNewProject={() => setShowNewProjectModal(true)}
            onImportMedia={() => setActiveTab('create')}
            onOpenSettings={() => {
              setActiveTab('settings');
              loadStorageStats();
            }}
            onOpenCommandPalette={() => setShowCommandPalette(true)}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
          />

          {/* Screen 1: Projects / Creative Workspace */}
          {activeTab === 'projects' && (
            <ProjectsWorkspace
              projects={projects}
              activeProject={activeProject}
              onSelectProject={selectProject}
              onOpenInEditor={handleOpenProjectInEditor}
              onCreateNewProject={() => setShowNewProjectModal(true)}
              onOpenImport={() => setActiveTab('create')}
              onRenameProject={(proj) => {
                setProjectToRename(proj);
                setRenameInput(proj.name);
                setShowRenameModal(true);
              }}
              onDeleteProject={(proj) => {
                setProjectToDelete(proj);
                setShowDeleteModal(true);
              }}
              activeJobId={activeJobId}
              jobStatus={jobStatus}
              onCancelJob={() => setShowCancelConfirmModal(true)}
              searchQuery={searchQuery}
            />
          )}

          {/* Screen 2: AI Clip Creation & Setup */}
          {(activeTab === 'create' || activeTab === 'new') && (
            <ClipCreationWorkspace
              selectedFile={selectedFile}
              onFileSelect={validateAndSetFile}
              sourceType={sourceType}
              setSourceType={setSourceType}
              urlInput={urlInput}
              setUrlInput={setUrlInput}
              ytMeta={ytMeta}
              ytLoading={ytLoading}
              ytError={ytError}
              onInspectUrl={handleInspectYoutube}
              selectedDuration={selectedDuration}
              setSelectedDuration={setSelectedDuration}
              selectedRatio={selectedRatio}
              setSelectedRatio={setSelectedRatio}
              selectedCaptionStyle={selectedCaptionStyle}
              setSelectedCaptionStyle={setSelectedCaptionStyle}
              smartFraming={smartFraming}
              setSmartFraming={setSmartFraming}
              instructions={instructions}
              setInstructions={setInstructions}
              targetClipCount={targetClipCount}
              setTargetClipCount={setTargetClipCount}
              isCustomClipCount={isCustomClipCount}
              setIsCustomClipCount={setIsCustomClipCount}
              customClipCountInput={customClipCountInput}
              setCustomClipCountInput={setCustomClipCountInput}
              hardwarePreference={hardwarePreference}
              setHardwarePreference={setHardwarePreference}
              hardwareInfo={hardwareInfo}
              onStartGeneration={handleStartClipping}
              isSubmitting={isUploading}
              clientError={clientError}
            />
          )}

          {/* Screen 2.5: Dedicated Processing Screen */}
          {activeTab === 'processing' && (
            <ProcessingWorkspace
              activeJobId={activeJobId}
              jobStatus={jobStatus}
              jobError={jobError}
              elapsedTimer={elapsedTimer}
              candidatesData={candidatesData}
              transcriptSegments={transcriptData?.segments || []}
              onCancelJob={() => setShowCancelConfirmModal(true)}
              onRunInBackground={() => setActiveTab('projects')}
              onOpenResults={() => setActiveTab('generation')}
            />
          )}

          {/* Screen 3: AI Generation & Results */}
          {activeTab === 'generation' && (
            <GenerationResultsWorkspace
              activeJobId={activeJobId}
              jobStatus={jobStatus}
              jobError={jobError}
              onCancelJob={() => setShowCancelConfirmModal(true)}
              elapsedTimer={elapsedTimer}
              candidatesData={candidatesData}
              onOpenInEditor={handleOpenInEditor}
              onOpenThumbnailModal={(cand) => {
                setThumbnailModalClip(cand);
                setThumbnailTimestamp(cand.start_seconds || 0);
              }}
              onOpenMetadataModal={(cand) => {
                setPreviewModalClip(cand);
                setMetaEditTitle(cand.title || '');
                setMetaEditDescription(cand.description || '');
                setMetaEditHashtags((cand.hashtags || []).join(' '));
                setMetaEditPlatform(cand.target_platform || 'generic');
              }}
              onOpenReselectModal={() => setShowReselectModal(true)}
              onDownloadPackage={handleDownloadExportPackage}
              isExportingPackage={exportPackageLoading}
              getClipStreamUrl={getClipStreamUrl}
              getClipDownloadUrl={getClipDownloadUrl}
              getClipThumbnailUrl={getClipThumbnailUrl}
              onOpenCaptions={() => setActiveTab('captions')}
              onOpenExport={() => setActiveTab('export')}
            />
          )}

          {/* Screen 4: Professional Clip Editor */}
          {activeTab === 'editor' && (
            <EditorWorkspace
              initialProjectId={editorProjectId}
              onExitEditor={() => setActiveTab('projects')}
              jobs={projects}
            />
          )}

          {/* Screen 5: Dedicated Caption Studio */}
          {activeTab === 'captions' && (
            <CaptionStudioWorkspace
              activeJobId={activeJobId}
              transcriptData={transcriptData}
              onSaveTranscript={handleSaveTranscriptSegments}
              isSavingTranscript={transcriptSaveLoading}
              onRerenderCaptions={handleRerenderWithCaptions}
              isRerendering={Boolean(rerenderLoading)}
              getClipStreamUrl={getClipStreamUrl}
            />
          )}

          {/* Screen 6: Export Center */}
          {activeTab === 'export' && (
            <ExportSettingsWorkspace
              activeProject={activeProject}
              hardwareInfo={hardwareInfo}
              storageStats={storageStats}
              renderHistory={editorRenders}
              activeRender={activeEditorRender}
              onStartRender={handleStartExportRender}
              isRendering={isExportRendering}
              onCancelRender={handleCancelExportRender}
              onRetryRender={handleRetryExportRender}
              onDownloadRender={(item) => window.open(getEditorRenderDownloadUrl(item.project_id, item.render_id))}
              onOpenStorageFolder={() => openStorageFolder('output')}
              onOpenStorageCleanup={() => setShowCleanupConfirmModal(true)}
              onRefreshHardware={refreshHardware}
            />
          )}

          {/* Screen 7: Settings & Storage */}
          {activeTab === 'settings' && (
            <SettingsWorkspace
              hardwareInfo={hardwareInfo}
              systemCapabilities={systemCapabilities}
              storageStats={storageStats}
              onCleanStorage={executeStorageCleanup}
              storageCleaning={storageLoading}
              onOpenCUDASetup={() => setShowCUDASetupModal(true)}
              onReopenOnboarding={() => setShowOnboarding(true)}
              appearanceSettings={appearanceSettings}
              onUpdateAppearance={updateAppearanceSettings}
            />
          )}
        </main>
      </div>

      {/* Reselect Highlights Modal */}
      {showReselectModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom" style={{ maxWidth: '440px' }}>
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>auto_fix_high</span>
              <span>Re-select Candidate Highlights</span>
            </h3>
            <p style={{ fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '12px' }}>
              Re-run viral scoring with updated target candidate count without re-transcribing.
            </p>
            <div className="modal-field-group">
              <label>Target Clip Count (1-20):</label>
              <input
                type="number"
                min="1"
                max="20"
                value={reselectCount}
                onChange={(e) => setReselectCount(Math.max(1, Math.min(20, parseInt(e.target.value, 10) || 1)))}
                className="input-custom-field"
              />
            </div>
            {reselectError && (
              <div className="trimmer-error-box" style={{ marginBottom: '12px' }}>
                <span className="material-symbols-outlined">error</span>
                <span>{reselectError}</span>
              </div>
            )}
            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowReselectModal(false)}
                disabled={reselectLoading}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-export-package"
                onClick={handleReselectCandidates}
                disabled={reselectLoading}
              >
                {reselectLoading ? 'Analyzing...' : 'Re-select Highlights'}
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

      {/* Phase 6: About & System Diagnostics Modal */}
      {showAboutModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom modal-about-card">
            <header className="about-header-banner">
              <img src={STITCH_LOGO_URL} alt="Ezy-Clipper" className="about-logo-img" />
              <div className="about-title-block">
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <h3>Ezy-Clipper</h3>
                  <span className="about-version-tag">v0.2.0-mvp</span>
                </div>
                <p style={{ fontSize: '13px', color: 'var(--text-secondary)', margin: 0 }}>
                  High-Performance Local-First Video Clipping & Repurposing Engine
                </p>
              </div>
            </header>

            <div>
              <h4 style={{ fontSize: '13px', textTransform: 'uppercase', color: 'var(--text-muted)', letterSpacing: '0.5px', marginBottom: '8px' }}>
                System Architecture & Diagnostics
              </h4>
              <div className="diagnostics-grid">
                <div className="diag-item-row">
                  <span className="diag-label">
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>api</span>
                    Backend API
                  </span>
                  <span className={`diag-value ${healthStatus?.status === 'ok' ? 'ok' : 'err'}`}>
                    {healthStatus?.status === 'ok' ? `Online (FastAPI v${healthStatus.version})` : 'Offline / Degraded'}
                  </span>
                </div>

                <div className="diag-item-row">
                  <span className="diag-label">
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>graphic_eq</span>
                    Whisper Transcription Engine
                  </span>
                  <span className={`diag-value ${healthStatus?.model_cached ? 'ok' : 'warn'}`}>
                    {healthStatus?.transcription_model || 'faster-whisper-small'} • {healthStatus?.model_cached ? 'Model Cached (Offline Ready)' : 'Pending Download (~480 MB)'}
                  </span>
                </div>

                <div className="diag-item-row">
                  <span className="diag-label">
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>memory</span>
                    Compute & Acceleration
                  </span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <span className={`diag-value ${hardwareInfo?.cuda_available ? 'ok' : 'ok'}`}>
                      {hardwareInfo?.active_device?.toUpperCase() || 'CPU'} ({hardwareInfo?.active_compute_type || 'int8'})
                    </span>
                    {hardwareInfo?.gpu_detected && !hardwareInfo?.cuda_available && (
                      <button
                        type="button"
                        className="btn-file-subtle"
                        style={{ padding: '2px 8px', fontSize: '11px', color: '#38bdf8' }}
                        onClick={() => {
                          setShowAboutModal(false);
                          setShowCUDASetupModal(true);
                        }}
                      >
                        ⚡ Set up GPU
                      </button>
                    )}
                  </div>
                </div>

                <div className="diag-item-row">
                  <span className="diag-label">
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>videocam</span>
                    FFmpeg / FFprobe Media Binaries
                  </span>
                  <span className={`diag-value ${healthStatus?.ffmpeg_available && healthStatus?.ffprobe_available ? 'ok' : 'err'}`}>
                    {healthStatus?.ffmpeg_available && healthStatus?.ffprobe_available ? 'Detected in PATH' : 'Missing Prerequisite'}
                  </span>
                </div>

                <div className="diag-item-row">
                  <span className="diag-label">
                    <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>hard_drive</span>
                    Storage & Disk Capacity
                  </span>
                  <span className={`diag-value ${healthStatus?.storage_writable ? 'ok' : 'err'}`}>
                    {healthStatus?.storage_writable ? `Writable (${formatBytes(storageStats?.disk_free_bytes || 0)} free on drive)` : 'Read-Only / Inaccessible'}
                  </span>
                </div>

                {hardwareInfo?.details && (
                  <div style={{ padding: '8px 12px', background: 'var(--surface-lowest)', borderRadius: 'var(--radius-sm)', fontSize: '12px', color: 'var(--text-secondary)', border: '1px solid var(--border-rim)' }}>
                    <strong>Hardware Detail:</strong> {hardwareInfo.details}
                  </div>
                )}
              </div>
            </div>

            <div className="privacy-banner">
              <span className="material-symbols-outlined" style={{ fontSize: '20px', color: '#10b981' }}>verified_user</span>
              <div>
                <strong>Local-First Privacy Guarantee:</strong>
                <p style={{ margin: '2px 0 0', fontSize: '12px' }}>
                  All video processing, speech transcription, candidate scoring, and video rendering execute 100% locally on your machine.
                  No video or transcript data is ever uploaded to external cloud APIs or remote GPU services.
                </p>
              </div>
            </div>

            <div className="modal-btn-row" style={{ justifyContent: 'flex-end' }}>
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowAboutModal(false)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* GPU Acceleration & CUDA Dependency Setup Modal */}
      <CUDASetupModal
        isOpen={showCUDASetupModal}
        onClose={() => setShowCUDASetupModal(false)}
        hardwareInfo={hardwareInfo}
        onSetupSuccess={() => {
          refreshHardware();
        }}
        onActivateGPU={(pref) => {
          setHardwarePreference(pref || 'gpu');
          refreshHardware();
        }}
      />

      {/* Phase 6: Confirm Storage Cleanup Modal */}
      {showCleanupConfirmModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom">
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: '#f59e0b' }}>cleaning_services</span>
              <span>Confirm Temporary Storage Cleanup</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              This action will delete temporary intermediate render workspaces, partial audio extractions, and cached artifacts.
              <strong> Completed clips, saved projects, and original source videos will NOT be modified or deleted.</strong>
            </p>
            {storageStats?.breakdown?.temp_artifacts_bytes > 0 && (
              <p style={{ fontSize: '12px', color: 'var(--text-primary)', margin: 0 }}>
                Estimated reclaimable space: <strong>{formatBytes(storageStats.breakdown.temp_artifacts_bytes)}</strong>
              </p>
            )}
            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowCleanupConfirmModal(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-cancel-job"
                onClick={() => {
                  setShowCleanupConfirmModal(false);
                  handleStorageCleanupAction(false);
                }}
              >
                Proceed with Cleanup
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Phase 6: Confirm Discard Transcript Edits Modal */}
      {showUnsavedTranscriptModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom">
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: '#f59e0b' }}>warning</span>
              <span>Discard Unsaved Transcript Edits?</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              You have modified words or segments in the transcript editor without saving. Closing now will discard all unsaved edits.
            </p>
            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowUnsavedTranscriptModal(false)}
              >
                Keep Editing
              </button>
              <button
                type="button"
                className="btn-cancel-job"
                onClick={() => {
                  setIsTranscriptDirty(false);
                  setShowUnsavedTranscriptModal(false);
                  setShowTranscriptModal(false);
                }}
              >
                Discard & Close
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Phase 6: Confirm Discard Clip Creator Metadata Modal */}
      {showUnsavedMetaModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="modal-card-custom">
            <h3 className="modal-card-title">
              <span className="material-symbols-outlined" style={{ color: '#f59e0b' }}>warning</span>
              <span>Discard Unsaved Creator Metadata?</span>
            </h3>
            <p style={{ fontSize: '13px', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
              You have edited the title, description, or tags for this clip without saving to the manifest. Do you want to discard your changes?
            </p>
            <div className="modal-btn-row">
              <button
                type="button"
                className="btn-file-subtle"
                onClick={() => setShowUnsavedMetaModal(false)}
              >
                Keep Editing
              </button>
              <button
                type="button"
                className="btn-cancel-job"
                onClick={() => {
                  setIsMetaDirty(false);
                  setShowUnsavedMetaModal(false);
                  handleClosePreview();
                }}
              >
                Discard & Close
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

      {/* Phase 2: Transcript and Caption Editor Modal */}
      {showTranscriptModal && (
        <div className="modal-overlay-custom" role="dialog" aria-modal="true">
          <div className="transcript-modal-card">
            <header className="transcript-editor-header">
              <div className="transcript-title-group">
                <h3>
                  <span className="material-symbols-outlined" style={{ color: 'var(--accent-primary)' }}>subtitles</span>
                  <span>Transcript & Caption Editor</span>
                </h3>
                <span className="transcript-version-pill">Version {transcriptData?.version || 1}</span>
                {isTranscriptDirty && (
                  <span className="transcript-dirty-pill">● Unsaved edits</span>
                )}
              </div>
              <button
                type="button"
                className="btn-modal-close"
                onClick={handleRequestCloseTranscriptModal}
                title="Close editor"
              >
                <span className="material-symbols-outlined">close</span>
              </button>
            </header>

            <div className="transcript-editor-toolbar">
              <div className="transcript-search-wrapper">
                <span className="material-symbols-outlined transcript-search-icon">search</span>
                <input
                  type="text"
                  className="transcript-search-input"
                  placeholder="Search spoken words or timestamps..."
                  value={transcriptSearch}
                  onChange={(e) => setTranscriptSearch(e.target.value)}
                />
              </div>

              <div className="transcript-toolbar-actions">
                <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '12px', color: 'var(--text-secondary)' }}>
                  Preset:
                  <select
                    className="transcript-preset-select"
                    value={selectedCaptionStyle.toLowerCase()}
                    onChange={(e) => setSelectedCaptionStyle(e.target.value)}
                  >
                    {CAPTION_STYLES.map((st) => (
                      <option key={st} value={st.toLowerCase()}>{st}</option>
                    ))}
                  </select>
                </label>

                <button
                  type="button"
                  className="btn-save-transcript"
                  onClick={handleSaveTranscript}
                  disabled={!isTranscriptDirty || transcriptSaveLoading}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                    {transcriptSaveLoading ? 'sync' : 'save'}
                  </span>
                  <span>{transcriptSaveLoading ? 'Saving...' : 'Save Transcript'}</span>
                </button>
              </div>
            </div>

            {transcriptSaveSuccess && (
              <div style={{ margin: '12px 24px 0', padding: '8px 14px', background: 'rgba(34, 197, 94, 0.15)', color: '#4ADE80', borderRadius: '6px', fontSize: '12px', border: '1px solid rgba(34, 197, 94, 0.3)' }}>
                ✓ {transcriptSaveSuccess}
              </div>
            )}

            {transcriptSaveError && (
              <div style={{ margin: '12px 24px 0', padding: '8px 14px', background: 'rgba(239, 68, 68, 0.15)', color: '#F87171', borderRadius: '6px', fontSize: '12px', border: '1px solid rgba(239, 68, 68, 0.3)' }}>
                ⚠️ {transcriptSaveError}
              </div>
            )}

            {rerenderSuccess && (
              <div style={{ margin: '12px 24px 0', padding: '8px 14px', background: 'rgba(59, 130, 246, 0.15)', color: '#60A5FA', borderRadius: '6px', fontSize: '12px', border: '1px solid rgba(59, 130, 246, 0.3)' }}>
                ✓ {rerenderSuccess}
              </div>
            )}

            {rerenderError && (
              <div style={{ margin: '12px 24px 0', padding: '8px 14px', background: 'rgba(239, 68, 68, 0.15)', color: '#F87171', borderRadius: '6px', fontSize: '12px', border: '1px solid rgba(239, 68, 68, 0.3)' }}>
                ⚠️ {rerenderError}
              </div>
            )}

            <div className="transcript-segments-scroll">
              {editedSegments.length === 0 ? (
                <div style={{ padding: '32px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '14px' }}>
                  No transcript segments found for this job.
                </div>
              ) : (
                editedSegments
                  .map((seg, origIdx) => ({ seg, origIdx }))
                  .filter(({ seg }) => {
                    if (!transcriptSearch.trim()) return true;
                    return seg.text.toLowerCase().includes(transcriptSearch.toLowerCase());
                  })
                  .map(({ seg, origIdx }) => (
                    <div
                      key={seg.id ?? origIdx}
                      className={`transcript-segment-card ${
                        transcriptSearch && seg.text.toLowerCase().includes(transcriptSearch.toLowerCase()) ? 'highlighted' : ''
                      }`}
                    >
                      <div className="transcript-segment-header">
                        <span className="transcript-timestamp-btn" title="Segment playback time range">
                          <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>schedule</span>
                          <span>{formatTimeOnly(seg.start)} – {formatTimeOnly(seg.end)}</span>
                        </span>
                        <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                          Segment #{origIdx + 1} • {seg.words ? `${seg.words.length} words` : 'Segment level'}
                        </span>
                      </div>

                      <textarea
                        className="transcript-segment-textarea"
                        value={seg.text}
                        onChange={(e) => handleSegmentTextChange(origIdx, e.target.value)}
                        placeholder="Speech phrase text..."
                        rows={2}
                      />

                      {seg.words && seg.words.length > 0 && (
                        <div className="transcript-words-accordion">
                          {seg.words.map((w, wIdx) => (
                            <span key={wIdx} className="transcript-word-chip" title={`${w.start}s – ${w.end}s`}>
                              <input
                                type="text"
                                className="transcript-word-input"
                                value={w.word}
                                onChange={(e) => handleWordTextChange(origIdx, wIdx, e.target.value)}
                              />
                              <span className="transcript-word-time">{w.start.toFixed(1)}s</span>
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))
              )}
            </div>

            <footer className="transcript-editor-footer">
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                <span style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>Re-render Clip:</span>
                {(candidatesData?.candidates || []).map((cand) => (
                  <button
                    key={cand.candidate_id}
                    type="button"
                    className="btn-rerender-clip"
                    onClick={() => handleRerenderClipAction(cand.candidate_id)}
                    disabled={Boolean(rerenderLoading) || isTranscriptDirty}
                    title={isTranscriptDirty ? "Save transcript before re-rendering clip" : `Re-render clip ${cand.candidate_id} with current transcript & captions`}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: '14px' }}>
                      {rerenderLoading === cand.candidate_id ? 'sync' : 'movie'}
                    </span>
                    <span>{rerenderLoading === cand.candidate_id ? 'Rendering...' : `${cand.candidate_id} (${cand.duration_seconds.toFixed(0)}s)`}</span>
                  </button>
                ))}
              </div>

              <div style={{ display: 'flex', gap: '10px' }}>
                <button
                  type="button"
                  className="btn-file-subtle"
                  onClick={handleRequestCloseTranscriptModal}
                >
                  Close
                </button>
                <button
                  type="button"
                  className="btn-save-transcript"
                  onClick={handleSaveTranscript}
                  disabled={!isTranscriptDirty || transcriptSaveLoading}
                >
                  <span className="material-symbols-outlined" style={{ fontSize: '16px' }}>
                    {transcriptSaveLoading ? 'sync' : 'save'}
                  </span>
                  <span>{transcriptSaveLoading ? 'Saving...' : 'Save Changes'}</span>
                </button>
              </div>
            </footer>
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
      {/* Aurora Glass Global Command Palette (Ctrl+K) */}
      <CommandPalette
        isOpen={showCommandPalette}
        onClose={() => setShowCommandPalette(false)}
        onNavigate={(tab) => {
          setActiveTab(tab);
          if (tab === 'export' || tab === 'settings') {
            loadStorageStats();
          }
        }}
        projects={projects}
        onSelectProject={(proj) => {
          selectProject(proj);
          setActiveTab('projects');
        }}
        onNewProject={() => setShowNewProjectModal(true)}
        onImportMedia={() => setActiveTab('create')}
        onOpenStorageCleanup={() => setShowCleanupConfirmModal(true)}
        onOpenCUDASetup={() => setShowCUDASetupModal(true)}
      />

      {/* Aurora Glass First-Launch Onboarding Modal */}
      <SplashOnboardingModal
        isOpen={showOnboarding}
        onClose={() => {
          setShowOnboarding(false);
          try {
            localStorage.setItem('ezy_aurora_onboarded', 'true');
          } catch (e) {
            console.warn(e);
          }
        }}
        hardwareInfo={hardwareInfo}
        systemCapabilities={systemCapabilities}
        onOpenCreate={() => {
          setShowOnboarding(false);
          try {
            localStorage.setItem('ezy_aurora_onboarded', 'true');
          } catch (e) {
            console.warn(e);
          }
          setActiveTab('create');
        }}
      />
    </div>
  );
}

export default App;
