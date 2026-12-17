"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, memo, useCallback, useEffect, useRef, useState } from "react";
import {
  Bookmark as BookmarkIcon, Check, ChevronDown, Clipboard, Download, FileAudio, LoaderCircle, Pencil,
  ListVideo, Play, Repeat2, RotateCcw, Search, Square, Trash2, X,
} from "lucide-react";
import { type LoopRange, loopRange, playMedia, Player } from "@/components/audio-player";
import { BookmarkEditor } from "@/components/bookmark-editor";
import { Alert, PageHead, StatusTag } from "@/components/workspace";
import { TranscriptText } from "@/components/transcript-text";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  type Bookmark, type Detail, type Job, type ReadingToken, type Segment, type SegmentReading, type VideoState,
  active, api, ApiError, editBookmark, errorText, modelLabel, removeBookmark, url,
} from "@/lib/api";
import { bytes, clock, cn, dateTime } from "@/lib/utils";

const formats = [
  ["txt", "TXT 纯文本"], ["timestamped", "TXT 带时间戳"], ["json", "JSON"],
  ["srt", "SRT 字幕"], ["vtt", "VTT 字幕"], ["md", "Markdown"],
] as const;

const rangeKey = ({ start, end }: LoopRange) => `${start}:${end}`;
type Seek = (seconds: number, playback?: "play" | "pause") => void;

function activeSegment(segments: Segment[], time: number) {
  let left = 0;
  let right = segments.length;
  while (left < right) {
    const middle = Math.floor((left + right) / 2);
    if (segments[middle].start <= time) left = middle + 1;
    else right = middle;
  }
  const segment = segments[left - 1];
  return segment && time < segment.end ? segment.id : undefined;
}

export function JobPage({ id, bookmarkId }: { id: string; bookmarkId?: string }) {
  const router = useRouter();
  const path = `/transcriptions/${id}`;
  const [job, setJob] = useState<Detail>();
  const [error, setError] = useState("");
  const [playError, setPlayError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmation, setConfirmation] = useState<"delete" | "retry">();
  const [time, setTime] = useState(0);
  const [loop, setLoop] = useState<LoopRange & { segmentId: number }>();
  const [playing, setPlaying] = useState(false);
  const [video, setVideo] = useState<VideoState>();
  const [videoAttempt, setVideoAttempt] = useState(0);
  const player = useRef<HTMLMediaElement>(null);
  const located = useRef<string>(undefined);
  const running = Boolean(job && active(job.status));
  const videoCandidate = Boolean(job && (/\.(mp4|mov|webm)$/i.test(job.fileName) ||
    ["MP4 / MOV", "MOV", "WebM / Matroska"].includes(job.mediaFormat)));
  const videoReady = video?.status === "ready";
  const offset = videoReady ? video.audioOffset : 0;
  const duration = job?.duration ?? 0;
  const source = job?.bookmarks.find((bookmark) => bookmark.id === bookmarkId);
  const sourceStart = source?.start;
  const contextSegmentId = source && (
    job?.segments.find((segment) => rangeKey(segment) === rangeKey(source)) ??
    job?.segments.find((segment) => segment.start < source.end && segment.end > source.start)
  )?.id;

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const data = await api<Detail>(path, { signal });
      if (!signal?.aborted) setJob(data);
    } catch (err) {
      if (!signal?.aborted) setError(errorText(err));
    }
  }, [path]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve().then(() => refresh(controller.signal));
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    if (!videoCandidate) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function check(prepare: boolean) {
      try {
        const status = await api<VideoState>(`${path}/video/${prepare ? "prepare" : "status"}`, {
          signal: controller.signal, method: prepare ? "POST" : "GET",
        });
        if (controller.signal.aborted) return;
        setVideo(status);
        if (status.status === "preparing" || status.status === "idle") {
          timer = setTimeout(() => void check(status.status === "idle"), 650);
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        const message = err instanceof ApiError && err.status === 404 && err.message === "Not Found"
          ? "本地服务尚未加载视频播放功能。请重启拾音，再打开这份转写。"
          : errorText(err);
        setVideo({ status: "failed", audioOffset: 0, error: message });
      }
    }
    void check(true);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, videoAttempt, videoCandidate]);

  useEffect(() => {
    if (!bookmarkId || sourceStart === undefined || located.current === bookmarkId) return;
    const media = player.current;
    if (!media) return;
    located.current = bookmarkId;
    media.currentTime = sourceStart + offset;
    const target = document.getElementById(contextSegmentId === undefined ? "playback" : `segment-${contextSegmentId}`);
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "center" });
  }, [bookmarkId, contextSegmentId, job?.audioAvailable, offset, sourceStart, videoReady]);

  useEffect(() => {
    if (!running) return;
    const controller = new AbortController();
    const events = new EventSource(url(`${path}/events`));
    events.addEventListener("progress", (event: MessageEvent<string>) => {
      const incoming = JSON.parse(event.data) as Job;
      if (!active(incoming.status)) {
        events.close();
        void refresh(controller.signal);
        return;
      }
      setJob((existing) => existing ? { ...existing, ...incoming } : existing);
    });
    events.onerror = () => { void refresh(controller.signal); };
    return () => { events.close(); controller.abort(); };
  }, [path, refresh, running]);

  async function action(name: "delete" | "retry" | "cancel") {
    setBusy(true);
    setConfirmation(undefined);
    setError("");
    setNotice("");
    try {
      if (name === "delete") {
        await api(path, { method: "DELETE" });
        router.push("/history");
        return;
      }
      const updated = await api<Job>(`${path}/${name}`, { method: "POST" });
      if (name === "retry") setLoop(undefined);
      setJob((existing) => ({
        ...updated,
        segments: name === "retry" && existing?.status === "completed" ? [] : existing?.segments ?? [],
        bookmarks: existing?.bookmarks ?? [],
      }));
    } catch (err) {
      setError(errorText(err));
    } finally { setBusy(false); }
  }

  const seek: Seek = useCallback((seconds, playback) => {
    const media = player.current;
    if (!media) return;
    setLoop(undefined);
    if (playback === "pause") media.pause();
    media.currentTime = seconds + offset;
    setTime(seconds);
    if (playback === "play") playMedia(media, setPlayError);
  }, [offset]);

  const toggleLoop = useCallback((segment: Segment) => {
    if (loop?.segmentId === segment.id) {
      setLoop(undefined);
      return;
    }
    const media = player.current;
    if (!media) return;
    const available = Number.isFinite(media.duration) ? media.duration - offset : duration;
    const range = loopRange(segment, available);
    if (!range) return;
    setLoop({ segmentId: segment.id, ...range });
    media.currentTime = range.start + offset;
    setTime(range.start);
    playMedia(media, setPlayError);
  }, [duration, loop?.segmentId, offset]);

  const save = useCallback(async (id: number, text: string) => {
    const segment = await api<Segment>(`${path}/segments/${id}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    setJob((existing) => existing && {
      ...existing, segments: existing.segments.map((item) => item.id === id ? segment : item),
      bookmarks: existing.bookmarks.map((item) => rangeKey(item) === rangeKey(segment)
        ? { ...item, text: segment.text } : item),
    });
    setNotice("修改已保存");
  }, [path]);

  const saveBookmark = useCallback(async (segment: Segment, existing: Bookmark | undefined, note: string) => {
    const bookmark = existing ? await editBookmark(existing.id, note)
      : await api<Bookmark>(`${path}/segments/${segment.id}/bookmark`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start: segment.start, end: segment.end, note }),
      });
    setJob((current) => current && {
      ...current, bookmarks: [...current.bookmarks.filter((item) => item.id !== bookmark.id), bookmark],
    });
    setNotice(existing ? "备注已保存" : "片段已收藏");
  }, [path]);

  const deleteBookmark = useCallback(async (bookmark: Bookmark) => {
    await removeBookmark(bookmark.id);
    setJob((current) => current && {
      ...current, bookmarks: current.bookmarks.filter((item) => item.id !== bookmark.id),
    });
    setNotice("已取消收藏");
  }, []);

  if (!job) return error ? <Alert>{error}</Alert> : <div className="loading"><LoaderCircle size={18} className="spin" /> 正在读取转写详情</div>;
  return <>
    <PageHead title={job.fileName} icon={FileAudio}
      description={`${job.mediaFormat} · ${bytes(job.fileSize)} · ${clock(job.duration)} · ${modelLabel(job.model)} · ${dateTime(job.createdAt)}`}
      action={<StatusTag status={job.status} cancelling={job.cancelRequested} />} />
    {error && <Alert>{error}</Alert>}
    {(job.status !== "completed" || job.error) && <Card className="progress-card">
      <div className="list-heading">
        <h2>{running ? "转写进度" : "任务进度"}</h2>
        <strong className="progress-percent">{Math.floor(job.progress * 100)}%</strong>
      </div>
      <progress aria-label="转写进度" max={1} value={job.progress} />
      <div className="progress-details">
        <div><span>已处理 / 总时长</span><strong>{clock(job.processedDuration)} / {clock(job.duration)}</strong></div>
        <div><span>已耗时</span><strong>{clock(job.processingTime)}</strong></div>
        <div><span>预计剩余</span><strong>{job.remainingTime === null ? "—" : clock(job.remainingTime)}</strong></div>
      </div>
      {job.error && <Alert>{job.error}</Alert>}
      {running && <Button variant="outline" size="sm" disabled={busy || job.cancelRequested} onClick={() => void action("cancel")}>
        <Square size={14} /> {job.cancelRequested ? "正在停止当前音频块" : "取消任务"}
      </Button>}
      {!running && <Button variant="outline" size="sm" disabled={busy} onClick={() => void action("retry")}>
        <RotateCcw size={14} /> {job.processedDuration ? "继续转写" : "重新转写"}
      </Button>}
    </Card>}
    {videoCandidate && (!video || video.status === "idle" || video.status === "preparing") &&
      <div className="loading" role="status"><LoaderCircle size={17} className="spin" /> 正在准备视频播放</div>}
    {video?.status === "failed" && <div className="button-row video-error">
      <Alert>{video.error}</Alert>
      <Button variant="outline" size="sm" onClick={() => { setVideo(undefined); setVideoAttempt((value) => value + 1); }}>
        重试准备视频
      </Button>
    </div>}
    {(job.audioAvailable || videoReady) && <Player path={path} mediaRef={player} time={time} total={job.duration}
      setTime={setTime} seek={seek} loop={loop} clearLoop={() => setLoop(undefined)}
      video={videoReady ? { offset, segments: job.segments } : undefined} onPlayingChange={setPlaying}
      error={playError} setError={setPlayError} />}
    {(job.segments.length > 0 || job.status === "completed") && <Transcript key={job.id} job={job} path={path}
      activeId={loop?.segmentId ?? activeSegment(job.segments, time)} playing={playing} video={videoReady}
      seek={seek} loopSegmentId={loop?.segmentId} toggleLoop={toggleLoop}
      save={save} saveBookmark={saveBookmark} deleteBookmark={deleteBookmark} setNotice={setNotice} />}
    {notice && <div className="notice" role="status"><Check size={16} /> {notice}</div>}
    {!running && <div className="detail-bottom">
      <Link className={buttonVariants({ variant: "ghost", size: "sm" })} href="/history">返回转写历史</Link>
      <div className="button-row">
        {job.status === "completed" && <Button variant="outline" size="sm" disabled={busy}
          onClick={() => setConfirmation("retry")}><RotateCcw size={15} /> 重新转写</Button>}
        <Button variant="danger" size="sm" disabled={busy}
          onClick={() => setConfirmation("delete")}><Trash2 size={15} /> 删除记录</Button>
      </div>
    </div>}
    {confirmation && <Confirm mode={confirmation} close={() => setConfirmation(undefined)}
      proceed={() => void action(confirmation)} />}
  </>;
}

function Confirm({ mode, close, proceed }: {
  mode: "delete" | "retry"; close: () => void; proceed: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  return <dialog className="confirm" ref={dialog} aria-labelledby="confirm-title"
    onCancel={(event) => { event.preventDefault(); close(); }}>
    <h2 id="confirm-title">{mode === "delete" ? "删除这条转写记录？" : "重新转写这份录音？"}</h2>
    <p>{mode === "delete" ? "拾音中的原始文件副本、播放媒体、逐字稿及这份录音的收藏会被永久删除。"
      : "当前逐字稿和手动修改将被新的转写结果替换。"}</p>
    <div className="button-row">
      <Button variant="outline" onClick={close} autoFocus>取消</Button>
      <Button variant={mode === "delete" ? "danger" : "default"} onClick={proceed}>{mode === "delete" ? "删除记录" : "重新转写"}</Button>
    </div>
  </dialog>;
}

const Transcript = memo(function Transcript({ job, path, activeId, playing, video, seek, loopSegmentId, toggleLoop,
  save, saveBookmark, deleteBookmark, setNotice }: {
  job: Detail; path: string; activeId?: number; playing: boolean; video: boolean; seek: Seek;
  loopSegmentId: number | undefined; toggleLoop: (segment: Segment) => void;
  save: (id: number, text: string) => Promise<void>;
  saveBookmark: (segment: Segment, existing: Bookmark | undefined, note: string) => Promise<void>;
  deleteBookmark: (bookmark: Bookmark) => Promise<void>; setNotice: (notice: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<number>();
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [bookmarking, setBookmarking] = useState<Segment>();
  const [splitWords, setSplitWords] = useState(true);
  const [showKana, setShowKana] = useState(true);
  const [follow, setFollow] = useState(true);
  const [readingError, setReadingError] = useState("");
  const [readingAttempt, setReadingAttempt] = useState(0);
  const [reading, setReading] = useState<{
    segments: Segment[];
    byId: Map<number, { text: string; tokens: ReadingToken[] }>;
  }>();
  const exports = useRef<HTMLDetailsElement>(null);
  const segmentList = useRef<HTMLOListElement>(null);
  const editable = job.status === "completed";
  const term = query.trim().toLocaleLowerCase();
  const transcript = job.segments;
  const segments = transcript.filter((segment) => segment.text.toLocaleLowerCase().includes(term));
  const bookmarks = new Map(job.bookmarks.map((bookmark) => [rangeKey(bookmark), bookmark]));
  const editingBookmark = bookmarking && bookmarks.get(rangeKey(bookmarking));
  const showReading = splitWords || showKana;
  const loadingReading = showReading && transcript.length > 0 && reading?.segments !== transcript;
  const canPlay = job.audioAvailable || video;

  useEffect(() => {
    if (!video || !follow || !playing || activeId === undefined || editing !== undefined || bookmarking) return;
    const list = segmentList.current;
    const row = list?.querySelector(`#segment-${activeId}`);
    if (!list || !row) return;
    const frame = list.getBoundingClientRect();
    const line = row.getBoundingClientRect();
    if (line.top < frame.top || line.bottom > frame.bottom) {
      list.scrollTop += line.top - frame.top - Math.max(0, (frame.height - line.height) / 2);
    }
  }, [activeId, bookmarking, editing, follow, playing, reading, term, video]);

  useEffect(() => {
    if (!loadingReading) return;
    const controller = new AbortController();
    void api<SegmentReading[]>(path + "/readings", { signal: controller.signal }).then((data) => {
      if (controller.signal.aborted) return;
      const byId = new Map(data.map(({ id, tokens }) => [
        id, { text: tokens.map((token) => token.text).join(""), tokens },
      ]));
      setReading({ segments: transcript, byId });
      setReadingError("");
    }, (err: unknown) => {
      if (!controller.signal.aborted) setReadingError(errorText(err));
    });
    return () => controller.abort();
  }, [loadingReading, path, readingAttempt, transcript]);

  function retryReadings() {
    setReadingError("");
    setReadingAttempt((count) => count + 1);
  }

  async function submit(event: FormEvent, segment: number) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await save(segment, draft);
      setEditing(undefined);
    } catch (err) {
      setError(errorText(err));
    } finally { setSaving(false); }
  }
  async function copy() {
    setError("");
    try {
      await navigator.clipboard.writeText(job.segments.map((segment) => segment.text).join("\n"));
      setNotice("已复制全文");
    } catch { setError("无法写入剪贴板。"); }
  }

  return <Card className="transcript-card">
    <div className="transcript-toolbar">
      <h2>逐字稿</h2>
      <div className="button-row">
        <Button variant="outline" size="sm" disabled={!job.segments.length} onClick={() => void copy()}>
          <Clipboard size={15} /> 复制全文
        </Button>
        {editable && <details className="export-menu" ref={exports}>
          <summary className={buttonVariants({ size: "sm" })}><Download size={15} /> 导出 <ChevronDown size={13} /></summary>
          <div className="export-list">
            {formats.map(([format, label]) => <a href={url(`${path}/export?format=${format}`)} key={format}
              onClick={() => { if (exports.current) exports.current.open = false; }}>{label}</a>)}
          </div>
        </details>}
      </div>
    </div>
    <div className="transcript-search">
      <label className="search-field"><Search size={17} />
        <input aria-label="搜索逐字稿" placeholder="搜索逐字稿" value={query}
          onChange={(event) => setQuery(event.target.value)} />
        {query && <button type="button" aria-label="清除搜索" onClick={() => setQuery("")}><X size={14} /></button>}
      </label>
      {transcript.length > 0 && <div className="reading-options button-row" role="group" aria-label="日语显示">
        <Button variant="outline" size="sm" aria-pressed={splitWords}
          onClick={() => { if (!splitWords && readingError) retryReadings(); setSplitWords(!splitWords); }}>
          分词
        </Button>
        <Button variant="outline" size="sm" aria-pressed={showKana}
          onClick={() => { if (!showKana && readingError) retryReadings(); setShowKana(!showKana); }}>
          假名注音
        </Button>
      </div>}
      {video && transcript.length > 0 && <Button variant="outline" size="sm" className="follow-transcript"
        aria-pressed={follow} onClick={() => setFollow(!follow)}><ListVideo size={15} /> 跟随播放</Button>}
      <span>{term ? `${segments.length} 条匹配` : `${transcript.length} 个片段`}</span>
    </div>
    {loadingReading && !readingError && <div className="reading-status" role="status">
      <LoaderCircle size={15} className="spin" /> 正在分析日语逐字稿
    </div>}
    {loadingReading && readingError && <div className="reading-status" role="alert">
      <span>{readingError}</span>
      <Button variant="outline" size="sm" onClick={retryReadings}>重试</Button>
    </div>}
    {error && <Alert>{error}</Alert>}
    {segments.length ? <ol ref={segmentList} className={cn("segments", video && "scrolling-transcript")}
      aria-label="转写片段" tabIndex={video ? 0 : undefined}>
      {segments.map((segment) => {
        const analysis = showReading ? reading?.byId.get(segment.id) : undefined;
        const looping = loopSegmentId === segment.id;
        const highlighted = activeId === segment.id;
        const saved = bookmarks.has(rangeKey(segment));
        return <li id={`segment-${segment.id}`} tabIndex={-1} key={segment.id}
          className={cn("segment", highlighted && "active-segment")}>
          <div className="segment-timing">
            <button type="button" className="timestamp" onClick={() => seek(segment.start, "play")}
              disabled={!canPlay} aria-label={`播放 ${clock(segment.start)}`}>
              <Play size={13} /> <span>{clock(segment.start)} – {clock(segment.end)}</span>
            </button>
            <Button className="segment-loop" variant="ghost" size="icon" disabled={!canPlay}
              aria-label={`循环播放 ${clock(segment.start)}`} aria-pressed={looping}
              title={looping ? "结束循环" : "循环播放"} onClick={() => toggleLoop(segment)}>
              <Repeat2 size={15} />
            </Button>
          </div>
          {editing === segment.id ? <form className="segment-edit" onSubmit={(event) => void submit(event, segment.id)}>
            <textarea lang="ja" value={draft} maxLength={12000} rows={3} aria-label="修改片段"
              onChange={(event) => setDraft(event.target.value)} autoFocus />
            <div className="button-row">
              <Button variant="outline" size="sm" disabled={saving} onClick={() => setEditing(undefined)}>取消</Button>
              <Button type="submit" size="sm" disabled={saving}><Check size={15} /> 保存修改</Button>
            </div>
          </form> : <TranscriptText text={segment.text} term={term} splitWords={splitWords} showKana={showKana}
            onActivate={video ? () => seek(segment.start, "pause") : undefined}
            tokens={analysis?.text === segment.text ? analysis.tokens : undefined} />}
          {editing !== segment.id && <div className="segment-actions">
            <Button variant="ghost" size="icon" className={saved ? "saved-segment" : undefined}
              aria-label={saved ? "编辑收藏" : "收藏片段"} title={saved ? "编辑收藏" : "收藏片段"}
              onClick={() => setBookmarking(segment)}>
              <BookmarkIcon size={16} fill={saved ? "currentColor" : "none"} />
            </Button>
            {editable && <Button variant="ghost" size="icon" aria-label="编辑片段"
              title="编辑片段" disabled={saving} onClick={() => { setEditing(segment.id); setDraft(segment.text); }}>
              <Pencil size={15} />
            </Button>}
          </div>}
        </li>;
      })}
    </ol> : <div className="list-empty">{term ? "没有匹配的片段。" : "音轨中没有识别出语音片段。"}</div>}
    {bookmarking && <BookmarkEditor text={bookmarking.text} note={editingBookmark?.note ?? ""}
      close={() => setBookmarking(undefined)} save={(note) => saveBookmark(bookmarking, editingBookmark, note)}
      remove={editingBookmark && (() => deleteBookmark(editingBookmark))} />}
  </Card>;
});
