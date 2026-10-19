const API_BASE = (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL) ||
  (typeof window !== 'undefined' && window.location?.origin && window.location.origin !== 'null' ? window.location.origin : 'http://127.0.0.1:8000');

export async function fetchHealth() {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4000);

  try {
    const res = await fetch(`${API_BASE}/api/health`, {
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
      },
    });
    clearTimeout(timeoutId);

    if (!res.ok) {
      return {
        connected: false,
        error: `Server returned HTTP ${res.status}`,
        data: null,
      };
    }

    const data = await res.json();
    return {
      connected: true,
      error: null,
      data,
    };
  } catch (err) {
    clearTimeout(timeoutId);
    let message = 'Backend unreachable';
    if (err.name === 'AbortError') {
      message = 'Health check request timed out';
    } else if (err.message) {
      message = err.message;
    }
    return {
      connected: false,
      error: message,
      data: null,
    };
  }
}

export function uploadVideoJob({
  file,
  durations,
  aspectRatio,
  captionStyle,
  instructions,
  projectId,
  targetClipCount,
  hardwarePreference,
  smartFraming = true,
  onProgress,
}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE}/api/jobs`);

    if (xhr.upload && onProgress) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          const percent = Math.round((event.loaded / event.total) * 100);
          onProgress(percent);
        }
      };
    }

    xhr.onload = () => {
      let respData;
      try {
        respData = JSON.parse(xhr.responseText);
      } catch {
        respData = { error: { message: xhr.responseText || 'Upload failed' } };
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(respData);
      } else {
        const errorObj = respData?.error || {
          code: `HTTP_${xhr.status}`,
          message: `Server returned error ${xhr.status}`,
        };
        reject(errorObj);
      }
    };

    xhr.onerror = () => {
      reject({
        code: 'NETWORK_ERROR',
        message: 'Network connection failed while uploading video.',
        action: 'Ensure the backend server is running on 127.0.0.1:8000.',
      });
    };

    const formData = new FormData();
    formData.append('file', file);
    if (durations && durations.length > 0) {
      formData.append('durations', JSON.stringify(durations));
    }
    if (aspectRatio) {
      formData.append('aspect_ratio', aspectRatio);
    }
    if (captionStyle) {
      formData.append('caption_style', captionStyle.toLowerCase());
    }
    if (instructions && instructions.trim()) {
      formData.append('instructions', instructions.trim());
    }
    if (projectId) {
      formData.append('project_id', projectId);
    }
    if (targetClipCount) {
      formData.append('target_clip_count', String(targetClipCount));
    }
    if (hardwarePreference) {
      formData.append('hardware_preference', hardwarePreference);
    }
    formData.append('smart_framing', String(smartFraming !== false));

    xhr.send(formData);
  });
}

export async function fetchJobStatus(jobId) {
  try {
    const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to query job status',
      },
      data: null,
    };
  }
}

export async function cancelJob(jobId) {
  try {
    const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to cancel job',
      },
      data: null,
    };
  }
}

export async function fetchTranscript(jobId) {
  try {
    const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/transcript`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to retrieve transcript',
      },
      data: null,
    };
  }
}

export async function updateTranscript(jobId, { segments, version }) {
  try {
    const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/transcript`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ segments, version }),
    });
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to update transcript',
      },
      data: null,
    };
  }
}

export async function rerenderClip(jobId, clipId, options = {}) {
  try {
    const res = await fetch(
      `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/render`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify({
          aspect_ratio: options.aspectRatio,
          caption_style: options.captionStyle,
          force: options.force !== false,
          options: options.captionOptions,
          smart_framing: options.smartFraming !== undefined ? options.smartFraming : undefined,
          start_seconds: options.startSeconds ?? options.start_seconds,
          end_seconds: options.endSeconds ?? options.end_seconds,
        }),
      }
    );
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to re-render clip',
      },
      data: null,
    };
  }
}

export async function fetchCandidates(jobId) {
  try {
    const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/candidates`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to retrieve candidates',
      },
      data: null,
    };
  }
}

export function getClipStreamUrl(jobId, clipId, aspectRatio, captionStyle) {
  const params = new URLSearchParams();
  if (aspectRatio) params.append('aspect_ratio', aspectRatio);
  if (captionStyle) params.append('caption_style', captionStyle);
  const q = params.toString() ? `?${params.toString()}` : '';
  return `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/stream${q}`;
}

export function getClipDownloadUrl(jobId, clipId, aspectRatio, captionStyle) {
  const params = new URLSearchParams();
  if (aspectRatio) params.append('aspect_ratio', aspectRatio);
  if (captionStyle) params.append('caption_style', captionStyle);
  const q = params.toString() ? `?${params.toString()}` : '';
  return `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/download${q}`;
}

export function getClipThumbnailUrl(jobId, clipId, cacheBust = null) {
  const base = `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/thumbnail`;
  return cacheBust ? `${base}?t=${encodeURIComponent(cacheBust)}` : base;
}

export async function fetchClipsList(jobId) {
  try {
    const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        error: data?.error || { message: `HTTP ${res.status}` },
        data: null,
      };
    }
    return {
      ok: true,
      status: res.status,
      error: null,
      data,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: {
        code: 'NETWORK_ERROR',
        message: err.message || 'Unable to list clips',
      },
      data: null,
    };
  }
}

export async function importVideoFromUrl({
  url,
  durations,
  aspectRatio,
  captionStyle,
  instructions,
  projectId,
  targetClipCount,
  hardwarePreference,
  smartFraming = true,
}) {
  const payload = {
    url,
    durations: durations && durations.length > 0 ? durations : [30],
    aspect_ratio: aspectRatio || '9:16',
    caption_style: (captionStyle || 'clean').toLowerCase(),
    instructions: instructions && instructions.trim() ? instructions.trim() : null,
    project_id: projectId || null,
    target_clip_count: targetClipCount || 3,
    hardware_preference: hardwarePreference || 'auto',
    smart_framing: smartFraming !== false,
  };

  const res = await fetch(`${API_BASE}/api/jobs/from-url`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  });

  const data = await res.json().catch(() => null);
  if (res.ok) {
    return data;
  }
  const errorObj = data?.error || (typeof data?.detail === 'object' ? data.detail : null) || {
    code: `HTTP_${res.status}`,
    message: (typeof data?.detail === 'string' ? data.detail : null) || `Server returned error ${res.status}`,
  };
  throw errorObj;
}

export async function fetchClipFraming(jobId, clipId) {
  try {
    const res = await fetch(
      `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/framing`,
      { headers: { Accept: 'application/json' } }
    );
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, data, error: null };
  } catch (err) {
    return { ok: false, error: { message: err.message }, data: null };
  }
}

export async function inspectYouTubeUrl({ url, apiKey }) {
  const payload = {
    url,
    api_key: apiKey || null,
  };

  const res = await fetch(`${API_BASE}/api/youtube/inspect`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  });

  const data = await res.json();
  if (res.ok) {
    return data;
  }
  const errorObj = data?.detail || data?.error || {
    code: `HTTP_${res.status}`,
    message: `Server returned error ${res.status}`,
  };
  throw errorObj;
}

export async function fetchSystemCapabilities(refresh = false) {
  try {
    const url = `${API_BASE}/api/system/capabilities${refresh ? '?refresh=true' : ''}`;
    const res = await fetch(url, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to fetch system capabilities' },
      data: null,
    };
  }
}

export async function refreshSystemCapabilities() {
  try {
    const res = await fetch(`${API_BASE}/api/system/capabilities/refresh`, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to refresh system capabilities' },
      data: null,
    };
  }
}

export async function fetchHardwareInfo() {
  try {
    const res = await fetch(`${API_BASE}/api/system/hardware`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to fetch hardware info' },
      data: null,
    };
  }
}

export async function fetchCUDADependencyStatus() {
  try {
    const res = await fetch(`${API_BASE}/api/system/cuda/status`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to fetch CUDA status' },
      data: null,
    };
  }
}

export async function triggerCUDAInstall(force = false) {
  try {
    const url = `${API_BASE}/api/system/cuda/install${force ? '?force=true' : ''}`;
    const res = await fetch(url, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to start CUDA installation' },
      data: null,
    };
  }
}

export async function fetchCUDAInstallStatus() {
  try {
    const res = await fetch(`${API_BASE}/api/system/cuda/install-status`, {
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to fetch install status' },
      data: null,
    };
  }
}

export async function cancelCUDAInstall() {
  try {
    const res = await fetch(`${API_BASE}/api/system/cuda/cancel`, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to cancel installation' },
      data: null,
    };
  }
}

export async function verifyCUDAInference() {
  try {
    const res = await fetch(`${API_BASE}/api/system/cuda/verify`, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
    const data = await res.json();
    if (!res.ok) {
      return { ok: false, error: data?.error || { message: `HTTP ${res.status}` }, data: null };
    }
    return { ok: true, error: null, data };
  } catch (err) {
    return {
      ok: false,
      error: { code: 'NETWORK_ERROR', message: err.message || 'Unable to execute CUDA verification' },
      data: null,
    };
  }
}

function parseErrorPayload(data, status) {
  let message = `Server returned HTTP ${status}`;
  let code = `HTTP_${status}`;

  if (typeof data === 'string' && data.trim()) {
    message = data.trim();
  } else if (data && typeof data === 'object') {
    if (data.detail) {
      if (typeof data.detail === 'string') {
        message = data.detail;
      } else if (typeof data.detail === 'object') {
        if (data.detail.message) message = data.detail.message;
        if (data.detail.code) code = data.detail.code;
        if (Array.isArray(data.detail) && data.detail.length > 0) {
          message = data.detail.map((e) => e.msg || e.message || JSON.stringify(e)).join('; ');
        }
      }
    } else if (data.error) {
      if (typeof data.error === 'string') {
        message = data.error;
      } else if (typeof data.error === 'object') {
        if (data.error.message) message = data.error.message;
        if (data.error.code) code = data.error.code;
      }
    } else if (data.message) {
      message = data.message;
      if (data.code) code = data.code;
    }
  }

  const err = new Error(message);
  err.code = code;
  err.status = status;
  err.data = data;
  return err;
}

export async function fetchProjects() {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/projects`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch (err) {
    const error = new Error(`Invalid JSON response from server (HTTP ${res.status}): ${err.message}`);
    error.code = 'INVALID_JSON_RESPONSE';
    error.status = res.status;
    throw error;
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  if (!data || typeof data !== 'object' || !Array.isArray(data.projects)) {
    const error = new Error(
      `Malformed API response: GET /api/projects expected an object with a 'projects' array, but received: ${JSON.stringify(data)}`
    );
    error.code = 'MALFORMED_API_RESPONSE';
    error.status = res.status;
    error.data = data;
    throw error;
  }

  return data.projects;
}

export async function fetchProject(projectId) {
  if (!projectId || typeof projectId !== 'string') {
    const err = new Error('Project ID is required and must be a string.');
    err.code = 'INVALID_PROJECT_ID';
    throw err;
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/api/projects/${encodeURIComponent(projectId.trim())}`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch (err) {
    const error = new Error(`Invalid JSON response from server (HTTP ${res.status}): ${err.message}`);
    error.code = 'INVALID_JSON_RESPONSE';
    error.status = res.status;
    throw error;
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  if (!data || typeof data !== 'object' || typeof data.project_id !== 'string') {
    const error = new Error(
      `Malformed API response: GET /api/projects/${projectId} expected a project object with 'project_id', received: ${JSON.stringify(data)}`
    );
    error.code = 'MALFORMED_API_RESPONSE';
    error.status = res.status;
    error.data = data;
    throw error;
  }

  return data;
}

export async function createProject({
  name,
  hardwarePreference,
  defaultDuration,
  defaultAspectRatio,
  defaultCaptionStyle,
  defaultClipCount,
  description,
}) {
  const cleanName = (name || '').trim();
  if (!cleanName) {
    const err = new Error('Project name cannot be empty.');
    err.code = 'INVALID_PROJECT_NAME';
    throw err;
  }

  const payload = {
    name: cleanName,
    hardware_preference: hardwarePreference || 'auto',
    default_clip_count: defaultClipCount || 3,
    default_duration: defaultDuration || 30,
    default_aspect_ratio: defaultAspectRatio || '9:16',
    default_caption_style: defaultCaptionStyle || 'clean',
  };
  if (description) {
    payload.description = description;
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/api/projects`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch (err) {
    const error = new Error(`Invalid JSON response from server (HTTP ${res.status}): ${err.message}`);
    error.code = 'INVALID_JSON_RESPONSE';
    error.status = res.status;
    throw error;
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  if (!data || typeof data !== 'object' || typeof data.project_id !== 'string') {
    const error = new Error(
      `Malformed API response: POST /api/projects expected a created project object with 'project_id', received: ${JSON.stringify(data)}`
    );
    error.code = 'MALFORMED_API_RESPONSE';
    error.status = res.status;
    error.data = data;
    throw error;
  }

  return data;
}

export async function updateProject(projectId, updates = {}) {
  if (!projectId || typeof projectId !== 'string') {
    const err = new Error('Project ID is required and must be a string.');
    err.code = 'INVALID_PROJECT_ID';
    throw err;
  }

  const payload = {};
  if (updates.name !== undefined) payload.name = updates.name.trim();
  if (updates.description !== undefined) payload.description = updates.description;
  if (updates.hardwarePreference !== undefined) payload.hardware_preference = updates.hardwarePreference;
  if (updates.hardware_preference !== undefined) payload.hardware_preference = updates.hardware_preference;
  if (updates.defaultClipCount !== undefined) payload.default_clip_count = updates.defaultClipCount;
  if (updates.default_clip_count !== undefined) payload.default_clip_count = updates.default_clip_count;
  if (updates.defaultDuration !== undefined) payload.default_duration = updates.defaultDuration;
  if (updates.default_duration !== undefined) payload.default_duration = updates.default_duration;
  if (updates.defaultAspectRatio !== undefined) payload.default_aspect_ratio = updates.defaultAspectRatio;
  if (updates.default_aspect_ratio !== undefined) payload.default_aspect_ratio = updates.default_aspect_ratio;
  if (updates.defaultCaptionStyle !== undefined) payload.default_caption_style = updates.defaultCaptionStyle;
  if (updates.default_caption_style !== undefined) payload.default_caption_style = updates.default_caption_style;

  let res;
  try {
    res = await fetch(`${API_BASE}/api/projects/${encodeURIComponent(projectId.trim())}`, {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch (err) {
    const error = new Error(`Invalid JSON response from server (HTTP ${res.status}): ${err.message}`);
    error.code = 'INVALID_JSON_RESPONSE';
    error.status = res.status;
    throw error;
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  if (!data || typeof data !== 'object' || typeof data.project_id !== 'string') {
    const error = new Error(
      `Malformed API response: PATCH /api/projects/${projectId} expected a project object with 'project_id', received: ${JSON.stringify(data)}`
    );
    error.code = 'MALFORMED_API_RESPONSE';
    error.status = res.status;
    error.data = data;
    throw error;
  }

  return data;
}

export async function deleteProject(projectId) {
  if (!projectId || typeof projectId !== 'string') {
    const err = new Error('Project ID is required and must be a string.');
    err.code = 'INVALID_PROJECT_ID';
    throw err;
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/api/projects/${encodeURIComponent(projectId.trim())}`, {
      method: 'DELETE',
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  return data;
}

export async function openStorageFolder({ targetType, projectId, jobId, clipId, path }) {
  const payload = {
    target_type: targetType || 'downloads',
    project_id: projectId || null,
    job_id: jobId || null,
    clip_id: clipId || null,
    path: path || null,
  };

  let res;
  try {
    res = await fetch(`${API_BASE}/api/storage/open-folder`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  return data;
}

export async function fetchThumbnailStatus(jobId, clipId) {
  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/thumbnail/status`,
    {
      headers: { Accept: 'application/json' },
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function setCustomThumbnail(jobId, clipId, timestampSeconds) {
  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/thumbnail/custom`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ timestamp_seconds: timestampSeconds }),
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function uploadCustomThumbnail(jobId, clipId, file) {
  const formData = new FormData();
  formData.append('file', file);

  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/thumbnail/upload`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
      },
      body: formData,
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function resetClipThumbnail(jobId, clipId) {
  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/thumbnail/reset`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
      },
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function regenerateClipThumbnail(jobId, clipId) {
  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(clipId)}/thumbnail/regenerate`,
    {
      method: 'POST',
      headers: {
        Accept: 'application/json',
      },
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export function getJobExportPackageUrl(jobId, options = {}) {
  const params = new URLSearchParams();
  if (options.clipIds && options.clipIds.length > 0) {
    params.set('clip_ids', options.clipIds.join(','));
  }
  if (options.includeTranscript === false) {
    params.set('include_transcript', 'false');
  }
  if (options.includeSubtitles === false) {
    params.set('include_subtitles', 'false');
  }
  if (options.includeThumbnails === false) {
    params.set('include_thumbnails', 'false');
  }
  const q = params.toString();
  return `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/export-package${q ? `?${q}` : ''}`;
}

export async function fetchJobExportManifest(jobId, clipIds = null) {
  const params = new URLSearchParams();
  if (clipIds && clipIds.length > 0) {
    params.set('clip_ids', clipIds.join(','));
  }
  const q = params.toString();
  const res = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/export-manifest${q ? `?${q}` : ''}`, {
    headers: { Accept: 'application/json' },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function fetchStorageStats() {
  const res = await fetch(`${API_BASE}/api/storage/stats`, {
    headers: { Accept: 'application/json' },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function cleanupStorage(options = {}) {
  const res = await fetch(`${API_BASE}/api/storage/cleanup`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      clean_temp: options.cleanTemp !== undefined ? options.cleanTemp : true,
      clean_failed_jobs: options.cleanFailedJobs !== undefined ? options.cleanFailedJobs : false,
      job_id: options.jobId || null,
      dry_run: options.dryRun !== undefined ? options.dryRun : false,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function updateClipMetadata(jobId, candidateId, metadata = {}) {
  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/clips/${encodeURIComponent(candidateId)}/metadata`,
    {
      method: 'PATCH',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        title: metadata.title !== undefined ? metadata.title : null,
        description: metadata.description !== undefined ? metadata.description : null,
        hashtags: metadata.hashtags !== undefined ? metadata.hashtags : null,
        target_platform: metadata.target_platform !== undefined ? metadata.target_platform : null,
        aspect_ratio: metadata.aspect_ratio !== undefined ? metadata.aspect_ratio : null,
      }),
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function reselectCandidates(jobId, { target_clip_count, durations, instructions } = {}) {
  const res = await fetch(
    `${API_BASE}/api/jobs/${encodeURIComponent(jobId)}/candidates/reselect`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({
        target_clip_count: target_clip_count || null,
        durations: durations || null,
        instructions: instructions !== undefined ? instructions : null,
      }),
    }
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

// ---------------------------------------------------------------------------
// Phase 11 Built-in Video Editor Client API
// ---------------------------------------------------------------------------

export async function fetchEditorProjects() {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  if (!data || typeof data !== 'object' || !Array.isArray(data.projects)) {
    const error = new Error(
      `Malformed API response: GET /api/editor/projects expected an object with a 'projects' array.`
    );
    error.code = 'MALFORMED_API_RESPONSE';
    error.status = res.status;
    error.data = data;
    throw error;
  }

  return data.projects;
}

export async function fetchEditorProject(projectId) {
  if (!projectId || typeof projectId !== 'string') {
    const err = new Error('Project ID is required and must be a string.');
    err.code = 'INVALID_PROJECT_ID';
    throw err;
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId.trim())}`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  if (!data || typeof data !== 'object' || typeof data.project_id !== 'string') {
    const error = new Error(
      `Malformed API response: GET /api/editor/projects/${projectId} expected project object with 'project_id'.`
    );
    error.code = 'MALFORMED_API_RESPONSE';
    error.status = res.status;
    error.data = data;
    throw error;
  }

  return data;
}

export async function createEditorProject({
  name,
  aspectRatio = '9:16',
  width,
  height,
  fps = 30.0,
  parentJobId,
} = {}) {
  const cleanName = (name || '').trim();
  if (!cleanName) {
    const err = new Error('Project name cannot be empty.');
    err.code = 'INVALID_PROJECT_NAME';
    throw err;
  }

  const payload = {
    name: cleanName,
    aspect_ratio: aspectRatio,
    width: width || null,
    height: height || null,
    fps: fps || 30.0,
    parent_job_id: parentJobId || null,
  };

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  return data;
}

export async function saveEditorProject(projectId, updates = {}) {
  if (!projectId || typeof projectId !== 'string') {
    const err = new Error('Project ID is required.');
    err.code = 'INVALID_PROJECT_ID';
    throw err;
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId.trim())}`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(updates),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  return data;
}

export async function deleteEditorProject(projectId) {
  if (!projectId || typeof projectId !== 'string') {
    const err = new Error('Project ID is required.');
    err.code = 'INVALID_PROJECT_ID';
    throw err;
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId.trim())}`, {
      method: 'DELETE',
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  return data;
}

export function uploadEditorMedia({ file, projectId, onProgress }) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
    xhr.open('POST', `${API_BASE}/api/editor/media/upload${query}`);

    if (xhr.upload && onProgress) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          const percent = Math.round((event.loaded / event.total) * 100);
          onProgress(percent);
        }
      };
    }

    xhr.onload = () => {
      let respData;
      try {
        respData = JSON.parse(xhr.responseText);
      } catch {
        respData = { error: { message: xhr.responseText || 'Media upload failed' } };
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(respData);
      } else {
        let msg = `Server returned error ${xhr.status}`;
        if (respData?.error?.message) {
          msg = respData.error.message;
        } else if (typeof respData?.detail === 'string') {
          msg = respData.detail;
        } else if (respData?.detail?.message) {
          msg = respData.detail.message;
        } else if (Array.isArray(respData?.detail)) {
          msg = respData.detail.map((d) => d.msg || JSON.stringify(d)).join(', ');
        }
        const errorObj = {
          code: respData?.error?.code || respData?.detail?.code || `HTTP_${xhr.status}`,
          message: msg,
          action: respData?.error?.action || respData?.detail?.action,
        };
        reject(errorObj);
      }
    };

    xhr.onerror = () => {
      reject({
        code: 'NETWORK_ERROR',
        message: 'Network connection failed while uploading editor media.',
        action: 'Ensure backend server is running.',
      });
    };

    const formData = new FormData();
    formData.append('file', file);
    if (projectId) {
      formData.append('project_id', projectId);
    }
    xhr.send(formData);
  });
}

export async function importAIClipToEditor({
  jobId,
  clipId,
  projectId,
  addToTimeline = true,
  trackId,
} = {}) {
  const payload = {
    job_id: jobId,
    clip_id: clipId,
    project_id: projectId || null,
    add_to_timeline: addToTimeline,
    track_id: trackId || null,
  };

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/media/import-clip`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }

  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }

  return data;
}

export function getEditorMediaStreamUrl(sourceId) {
  if (!sourceId) return '';
  return `${API_BASE}/api/editor/media/${encodeURIComponent(sourceId)}/stream`;
}

export function resolveMediaStreamUrl(streamUrlOrSourceId) {
  if (!streamUrlOrSourceId) return '';
  if (typeof streamUrlOrSourceId !== 'string') return '';
  if (streamUrlOrSourceId.startsWith('http://') || streamUrlOrSourceId.startsWith('https://')) {
    return streamUrlOrSourceId;
  }
  if (streamUrlOrSourceId.startsWith('/api/')) {
    return `${API_BASE}${streamUrlOrSourceId}`;
  }
  return `${API_BASE}/api/editor/media/${encodeURIComponent(streamUrlOrSourceId)}/stream`;
}

export async function fetchCampaignPresets() {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/campaign-presets`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }
  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function importSRTSubtitles({
  projectId,
  srtContent,
  trackId = 'track_txt_1',
  offsetSeconds = 0.0,
  stylePreset = 'social_bold',
} = {}) {
  const payload = {
    srt_content: srtContent,
    track_id: trackId,
    offset_seconds: offsetSeconds,
    style_preset: stylePreset,
  };

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/captions/import-srt`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function exportSRTSubtitles(projectId) {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/captions/export-srt`);
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  if (!res.ok) {
    let data;
    try {
      data = await res.json();
    } catch {
      data = {};
    }
    throw parseErrorPayload(data, res.status);
  }

  return await res.text();
}

export async function generateCaptionsFromTranscript({
  projectId,
  jobId,
  trackId = 'track_txt_1',
  stylePreset = 'social_bold',
} = {}) {
  const payload = {
    job_id: jobId || null,
    track_id: trackId,
    style_preset: stylePreset,
  };

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/captions/generate-from-transcript`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

// ---------------------------------------------------------------------------
// Phase 13 Multitrack Video Rendering API Client
// ---------------------------------------------------------------------------

export async function startEditorRender(projectId, expectedVersion, settings = {}) {
  const payload = {
    expected_version: Number(expectedVersion),
    settings: {
      width: settings.width || null,
      height: settings.height || null,
      fps: settings.fps ? Number(settings.fps) : null,
      encoder: settings.encoder || 'auto',
      quality: settings.quality || 'high',
      audio_bitrate: settings.audio_bitrate || '192k',
      burn_captions: settings.burn_captions !== false,
    },
  };

  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/render`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(payload),
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function fetchEditorRenderStatus(projectId, renderId) {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/render/${encodeURIComponent(renderId)}`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function fetchEditorRenders(projectId) {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/renders`, {
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data.renders || [];
}

export async function cancelEditorRender(projectId, renderId) {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/render/${encodeURIComponent(renderId)}/cancel`, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export async function retryEditorRender(projectId, renderId) {
  let res;
  try {
    res = await fetch(`${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/render/${encodeURIComponent(renderId)}/retry`, {
      method: 'POST',
      headers: { Accept: 'application/json' },
    });
  } catch (err) {
    const error = new Error(err.message || 'Unable to connect to Ezy-Clipper server.');
    error.code = 'NETWORK_ERROR';
    throw error;
  }

  let data;
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw parseErrorPayload(data, res.status);
  }
  return data;
}

export function getEditorRenderDownloadUrl(projectId, renderId) {
  return `${API_BASE}/api/editor/projects/${encodeURIComponent(projectId)}/render/${encodeURIComponent(renderId)}/download`;
}

