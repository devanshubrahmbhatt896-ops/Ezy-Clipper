const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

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
}) {
  const payload = {
    url,
    durations: durations && durations.length > 0 ? durations : [30],
    aspect_ratio: aspectRatio || '9:16',
    caption_style: (captionStyle || 'clean').toLowerCase(),
    instructions: instructions && instructions.trim() ? instructions.trim() : null,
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


