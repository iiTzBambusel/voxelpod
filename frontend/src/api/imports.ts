import { ApiError, apiRequest, getCsrfToken } from "./client";
import type { ImportAnalysisResponse, ImportFinalizeRequest } from "../types/imports";
import type { Server } from "../types/server";

export interface ImportUploadHandle {
  promise: Promise<ImportAnalysisResponse>;
  abort: () => void;
}

export function uploadImportArchive(
  file: File,
  onProgress?: (loaded: number, total: number) => void,
): ImportUploadHandle {
  const xhr = new XMLHttpRequest();
  const params = new URLSearchParams({ filename: file.name });

  const promise = new Promise<ImportAnalysisResponse>((resolve, reject) => {
    xhr.open("POST", `/api/servers/import/upload?${params.toString()}`, true);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("Accept", "application/json");
    const csrf = getCsrfToken();
    if (csrf) {
      xhr.setRequestHeader("X-CSRF-Token", csrf);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(event.loaded, event.total);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as ImportAnalysisResponse);
        } catch {
          reject(new ApiError(xhr.status, "Invalid import analysis response."));
        }
        return;
      }
      let message =
        xhr.status === 413
          ? "Archive exceeds the upload or extraction limit (check VoxelPod or reverse proxy body limit)."
          : xhr.status === 507
            ? "Insufficient disk space on the server to store or extract this archive."
            : `Upload failed with HTTP ${xhr.status}`;
      try {
        const parsed = JSON.parse(xhr.responseText) as { detail?: string };
        if (typeof parsed.detail === "string" && parsed.detail.trim()) {
          message = parsed.detail;
        }
      } catch {
        // Keep default message
      }
      reject(new ApiError(xhr.status, message));
    };

    xhr.onerror = () => {
      reject(new ApiError(0, "Network error while uploading archive."));
    };

    xhr.onabort = () => {
      reject(new ApiError(0, "Upload cancelled."));
    };

    xhr.send(file);
  });

  return {
    promise,
    abort: () => xhr.abort(),
  };
}

export function finalizeServerImport(
  importId: string,
  payload: ImportFinalizeRequest,
): Promise<Server> {
  return apiRequest<Server>(`/api/servers/import/${encodeURIComponent(importId)}/finalize`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function discardServerImport(importId: string): Promise<void> {
  return apiRequest<void>(`/api/servers/import/${encodeURIComponent(importId)}`, {
    method: "DELETE",
  });
}
