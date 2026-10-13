const API_BASE = (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL) || 'http://127.0.0.1:8000';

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
    const error = new Error(err.message || 'Unable to connect to Clipper AI server.');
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
    const error = new Error(err.message || 'Unable to connect to Clipper AI server.');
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
    const error = new Error(err.message || 'Unable to connect to Clipper AI server.');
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
    const error = new Error(err.message || 'Unable to connect to Clipper AI server.');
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
    const error = new Error(err.message || 'Unable to connect to Clipper AI server.');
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
    const error = new Error(err.message || 'Unable to connect to Clipper AI server.');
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




