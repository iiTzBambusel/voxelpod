import { ApiError, apiRequest, getCsrfToken } from "./client";
import type {
  FileBulkDeleteResponse,
  FileContentResponse,
  FileEntry,
  FileListResponse,
} from "../types/files";

export function listServerFiles(serverId: string, path = ""): Promise<FileListResponse> {
  const query = path ? `?path=${encodeURIComponent(path)}` : "";
  return apiRequest<FileListResponse>(`/api/servers/${encodeURIComponent(serverId)}/files${query}`);
}

export function getServerFileContent(
  serverId: string,
  path: string,
): Promise<FileContentResponse> {
  return apiRequest<FileContentResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/files/content?path=${encodeURIComponent(path)}`,
  );
}

export function saveServerFileContent(
  serverId: string,
  path: string,
  content: string,
): Promise<FileEntry> {
  return apiRequest<FileEntry>(`/api/servers/${encodeURIComponent(serverId)}/files/content`, {
    method: "PUT",
    body: JSON.stringify({ path, content }),
  });
}

export function createServerDirectory(
  serverId: string,
  path: string,
  name: string,
): Promise<FileEntry> {
  return apiRequest<FileEntry>(`/api/servers/${encodeURIComponent(serverId)}/files/mkdir`, {
    method: "POST",
    body: JSON.stringify({ path, name }),
  });
}

export function renameServerFile(
  serverId: string,
  path: string,
  newName: string,
): Promise<FileEntry> {
  return apiRequest<FileEntry>(`/api/servers/${encodeURIComponent(serverId)}/files/rename`, {
    method: "POST",
    body: JSON.stringify({ path, new_name: newName }),
  });
}

export function deleteServerFile(serverId: string, path: string): Promise<void> {
  return apiRequest<void>(
    `/api/servers/${encodeURIComponent(serverId)}/files?path=${encodeURIComponent(path)}`,
    { method: "DELETE" },
  );
}

export function bulkDeleteServerFiles(
  serverId: string,
  paths: string[],
): Promise<FileBulkDeleteResponse> {
  return apiRequest<FileBulkDeleteResponse>(
    `/api/servers/${encodeURIComponent(serverId)}/files/bulk-delete`,
    {
      method: "POST",
      body: JSON.stringify({ paths }),
    },
  );
}

export function getServerFileDownloadUrl(serverId: string, path = ""): string {
  return `/api/servers/${encodeURIComponent(serverId)}/files/download?path=${encodeURIComponent(path)}`;
}

function parseFilenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const utf8Match = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      // Fallback below
    }
  }
  const basicMatch = /filename="([^"]+)"/i.exec(header);
  if (basicMatch?.[1]) {
    return basicMatch[1];
  }
  return fallback;
}

export async function downloadSelectedFilesZip(serverId: string, paths: string[]): Promise<void> {
  const csrf = getCsrfToken();
  const headers = new Headers({
    "Content-Type": "application/json",
    Accept: "application/zip, application/json",
  });
  if (csrf) {
    headers.set("X-CSRF-Token", csrf);
  }

  const response = await fetch(
    `/api/servers/${encodeURIComponent(serverId)}/files/download-zip`,
    {
      method: "POST",
      headers,
      credentials: "same-origin",
      body: JSON.stringify({ paths }),
    },
  );

  if (!response.ok) {
    let message = `Download failed with HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (typeof payload.detail === "string" && payload.detail.trim()) {
        message = payload.detail;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(response.status, message);
  }

  const blob = await response.blob();
  const filename = parseFilenameFromDisposition(
    response.headers.get("Content-Disposition"),
    `${serverId}-selection.zip`,
  );
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

export interface UploadFileHandle {
  promise: Promise<FileEntry>;
  abort: () => void;
}

export function uploadServerFile(
  serverId: string,
  options: {
    path: string;
    file: File;
    relativePath?: string;
    overwrite?: boolean;
    onProgress?: (loaded: number, total: number) => void;
  },
): UploadFileHandle {
  const xhr = new XMLHttpRequest();
  const params = new URLSearchParams({
    path: options.path,
    filename: options.file.name,
    overwrite: options.overwrite ? "true" : "false",
  });
  if (options.relativePath) {
    params.set("relative_path", options.relativePath);
  }

  const promise = new Promise<FileEntry>((resolve, reject) => {
    xhr.open(
      "POST",
      `/api/servers/${encodeURIComponent(serverId)}/files/upload?${params.toString()}`,
      true,
    );
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("Accept", "application/json");
    const csrf = getCsrfToken();
    if (csrf) {
      xhr.setRequestHeader("X-CSRF-Token", csrf);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && options.onProgress) {
        options.onProgress(event.loaded, event.total);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as FileEntry);
        } catch {
          reject(new ApiError(xhr.status, "Invalid upload response from server."));
        }
        return;
      }

      let message =
        xhr.status === 413
          ? "File exceeds the upload size limit (check VoxelPod or reverse proxy body limit)."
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
      reject(new ApiError(0, "Network error while uploading file."));
    };

    xhr.onabort = () => {
      reject(new ApiError(0, "Upload cancelled."));
    };

    xhr.send(options.file);
  });

  return {
    promise,
    abort: () => xhr.abort(),
  };
}
