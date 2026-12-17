export type Status = "pending" | "preprocessing" | "running" | "completed" | "failed" | "cancelled" | "interrupted";
export type Segment = { id: number; start: number; end: number; text: string };
export type Bookmark = { id: string; start: number; end: number; text: string; note: string };
export type SavedBookmark = Bookmark & { jobId: string; fileName: string; duration: number; audioAvailable: boolean };
export type ReadingToken = { text: string; kana: string | null };
export type SegmentReading = { id: number; tokens: ReadingToken[] };
export type VideoState = {
  status: "idle" | "preparing" | "ready" | "audio-only" | "failed";
  audioOffset: number;
  error: string | null;
};

export type Job = {
  id: string;
  fileName: string;
  fileSize: number;
  mediaFormat: string;
  duration: number;
  createdAt: string;
  updatedAt: string;
  status: Status;
  processingTime: number;
  processedDuration: number;
  progress: number;
  remainingTime: number | null;
  cancelRequested: boolean;
  audioAvailable: boolean;
  error: string | null;
  language: string;
  model: string;
};
export type Detail = Job & { segments: Segment[]; bookmarks: Bookmark[] };
export const modelNames = {
  "kotoba-whisper-v2.0": "Kotoba-Whisper v2.0",
  "ruby-asr-1.7b": "Ruby-ASR 1.7B",
};
export type ModelName = keyof typeof modelNames;
export function modelLabel(name: string) {
  return modelNames[name as ModelName] ?? name;
}
export type ModelFiles = {
  name: string;
  source: string;
  path: string;
  expectedBytes: number;
  downloadedBytes: number;
  verified: boolean;
  downloadState: string;
  downloadError: string | null;
  device: string;
};
export type Model = ModelFiles & {
  ruby: ModelFiles;
  defaultModel: ModelName;
  loaded: boolean;
  operation: string | null;
  operationRunning: boolean;
  operationError: string | null;
  verifiedAt: number | null;
  workerOnline: boolean;
  mlxSupported: boolean;
};
export type System = {
  os: string;
  arch: string;
  chip: string;
  memory: string | null;
  diskAvailableBytes: number;
  mlxSupported: boolean;
  ffmpegAvailable: boolean;
  workerOnline: boolean;
  python: string;
  dataPath: string;
  maxUploadBytes: number;
  maxDurationHours: number;
};

export const statusLabels: Record<Status, string> = {
  pending: "等待中", preprocessing: "正在处理音轨", running: "正在转写", completed: "已完成",
  failed: "失败", cancelled: "已取消", interrupted: "已中断",
};
export const active = (status: Status) => ["pending", "preprocessing", "running"].includes(status);
export const url = (path: string) =>
  `http://127.0.0.1:${process.env.NEXT_PUBLIC_KOTOBA_API_PORT ?? "8000"}/api${path}`;

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url(path), { ...options, cache: "no-store" });
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error;
    throw Error("无法连接本地服务，请确认拾音仍在运行。");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new ApiError(response.status, typeof data.detail === "string" ? data.detail : `请求失败（${response.status}）`);
  }
  return (response.status === 204 || response.status === 202 ? undefined : await response.json()) as T;
}

export function editBookmark(id: string, note: string) {
  return api<Bookmark>(`/bookmarks/${id}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note }),
  });
}

export function removeBookmark(id: string) {
  return api<void>(`/bookmarks/${id}`, { method: "DELETE" });
}

export function upload(file: File, model: ModelName, vocabulary: string, onProgress: (progress: number) => void): Promise<Job> {
  return new Promise((resolve, reject) => {
    const upload = new XMLHttpRequest();
    upload.open("POST", url("/transcriptions"));
    upload.responseType = "json";
    upload.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    upload.onerror = () => reject(Error("无法连接本地服务。"));
    upload.onload = () => {
      if (upload.status === 201) resolve(upload.response as Job);
      else reject(Error(typeof upload.response?.detail === "string"
        ? upload.response.detail : `导入失败（${upload.status}）`));
    };
    const body = new FormData();
    body.append("file", file);
    body.append("model", model);
    if (vocabulary.trim()) body.append("vocabulary", vocabulary.trim());
    upload.send(body);
  });
}

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}
