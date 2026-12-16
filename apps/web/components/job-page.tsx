"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  AudioLines, Check, ChevronDown, Clipboard, Download, FileAudio, LoaderCircle, Pause, Pencil,
  Play, Repeat2, RotateCcw, Search, Square, Trash2, X,
} from "lucide-react";
import { Alert, PageHead, StatusTag } from "@/components/workspace";
import { TranscriptText } from "@/components/transcript-text";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  type Detail, type Job, type ReadingToken, type Segment, type SegmentReading, active, api, errorText, modelLabel, url,
} from "@/lib/api";
import { bytes, clock, cn, dateTime, shortTime } from "@/lib/utils";

const formats = [
  ["txt", "TXT 纯文本"], ["timestamped", "TXT 带时间戳"], ["json", "JSON"],
  ["srt", "SRT 字幕"], ["vtt", "VTT 字幕"], ["md", "Markdown"],
] as const;

const LOOP_PADDING = 0.25;
type SegmentLoop = { segmentId: number; start: number; end: number };

function playAudio(audio: HTMLAudioElement, setError: (message: string) => void) {
  void audio.play().catch((error: unknown) => {
    if (error instanceof DOMException && error.name === "AbortError") return;
    setError("无法播放音轨。");
  });
}

export function JobPage({ id }: { id: string }) {
  const router = useRouter();
  const path = `/transcriptions/${id}`;
  const [job, setJob] = useState<Detail>();
  const [error, setError] = useState("");
  const [playError, setPlayError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmation, setConfirmation] = useState<"delete" | "retry">();
  const [time, setTime] = useState(0);
  const [loop, setLoop] = useState<SegmentLoop>();
  const player = useRef<HTMLAudioElement>(null);
  const running = Boolean(job && active(job.status));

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
      }));
    } catch (err) {
      setError(errorText(err));
    } finally { setBusy(false); }
  }

  const seek = (seconds: number, play = false) => {
    const audio = player.current;
    if (!audio) return;
    setLoop(undefined);
    audio.currentTime = seconds;
    setTime(seconds);
    if (play) playAudio(audio, setPlayError);
  };

  function toggleLoop(segment: Segment) {
    if (loop?.segmentId === segment.id) {
      setLoop(undefined);
      return;
    }
    const audio = player.current;
    if (!audio || !job) return;
    const duration = Number.isFinite(audio.duration) ? audio.duration : job.duration;
    const start = Math.max(0, segment.start - LOOP_PADDING);
    const end = Math.min(duration, segment.end + LOOP_PADDING);
    if (end <= start) return;
    setLoop({ segmentId: segment.id, start, end });
    audio.currentTime = start;
    setTime(start);
    playAudio(audio, setPlayError);
  }

  async function save(id: number, text: string) {
    const segment = await api<Segment>(`${path}/segments/${id}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    setJob((existing) => existing && {
      ...existing, segments: existing.segments.map((item) => item.id === id ? segment : item),
    });
    setNotice("修改已保存");
  }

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
    {job.audioAvailable && <Player path={path} player={player} time={time} total={job.duration}
      setTime={setTime} seek={seek} loop={loop} clearLoop={() => setLoop(undefined)}
      error={playError} setError={setPlayError} />}
    {(job.segments.length > 0 || job.status === "completed") && <Transcript key={job.id} job={job} path={path}
      time={time} seek={seek} loopSegmentId={loop?.segmentId} toggleLoop={toggleLoop}
      save={save} setNotice={setNotice} />}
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
    <p>{mode === "delete" ? "拾音中的原始文件副本、播放音轨及逐字稿会被永久删除。"
      : "当前逐字稿和手动修改将被新的转写结果替换。"}</p>
    <div className="button-row">
      <Button variant="outline" onClick={close} autoFocus>取消</Button>
      <Button variant={mode === "delete" ? "danger" : "default"} onClick={proceed}>{mode === "delete" ? "删除记录" : "重新转写"}</Button>
    </div>
  </dialog>;
}

function Player({ path, player, time, total, setTime, seek, loop, clearLoop, error, setError }: {
  path: string; player: React.RefObject<HTMLAudioElement | null>; time: number; total: number;
  setTime: (time: number) => void; seek: (time: number) => void;
  loop: SegmentLoop | undefined; clearLoop: () => void; error: string; setError: (error: string) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const rewindLoop = useCallback((audio: HTMLAudioElement, ended = false) => {
    if (!loop || audio.seeking || (audio.paused && !ended)) return false;
    const end = Number.isFinite(audio.duration) ? Math.min(loop.end, audio.duration) : loop.end;
    if (end <= loop.start || (!ended && audio.currentTime < end)) return false;
    audio.currentTime = loop.start;
    setTime(loop.start);
    if (ended) playAudio(audio, setError);
    return true;
  }, [loop, setError, setTime]);

  useEffect(() => {
    const audio = player.current;
    if (!loop || !playing || !audio) return;
    // Check the boundary between timeupdate events while this tab is visible.
    const check = () => {
      if (audio.paused) return;
      rewindLoop(audio);
      frame = requestAnimationFrame(check);
    };
    let frame = requestAnimationFrame(check);
    return () => cancelAnimationFrame(frame);
  }, [loop, player, playing, rewindLoop]);

  function toggle() {
    const audio = player.current;
    if (!audio) return;
    if (!audio.paused) audio.pause();
    else playAudio(audio, setError);
  }

  return <Card className="audio-card">
    <audio ref={player} src={url(`${path}/audio`)} preload="metadata"
      onPlay={() => { setPlaying(true); setError(""); }}
      onPause={() => setPlaying(false)}
      onEnded={(event) => { if (!rewindLoop(event.currentTarget, true)) setPlaying(false); }}
      onTimeUpdate={(event) => {
        const audio = event.currentTarget;
        if (!rewindLoop(audio)) setTime(audio.currentTime);
      }}
      onError={() => setError("无法读取播放音轨。")} />
    <div className="card-heading">
      <span className="section-icon"><AudioLines size={19} /></span><h2>播放音轨</h2>
      {loop && <Button className="stop-loop" variant="outline" size="sm" onClick={clearLoop}>
        <Repeat2 size={15} /> 结束循环
      </Button>}
    </div>
    <div className="audio-controls">
      <Button size="icon" className="play-button" aria-label={playing ? "暂停" : "播放"} onClick={toggle}>
        {playing ? <Pause size={20} fill="currentColor" /> : <Play size={20} fill="currentColor" />}
      </Button>
      <span className="player-time">{shortTime(time)}</span>
      <input type="range" min={0} max={total || 1} step={0.05} value={Math.min(total, time)}
        onChange={(event) => seek(Number(event.target.value))} aria-label="播放进度" />
      <span className="player-time">{shortTime(total)}</span>
      <select aria-label="播放速度" value={speed} onChange={(event) => {
        const value = Number(event.target.value);
        setSpeed(value);
        if (player.current) player.current.playbackRate = value;
      }}>
        {[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((value) => <option key={value} value={value}>{value}×</option>)}
      </select>
    </div>
    {error && <Alert>{error}</Alert>}
  </Card>;
}

function Transcript({ job, path, time, seek, loopSegmentId, toggleLoop, save, setNotice }: {
  job: Detail; path: string; time: number; seek: (seconds: number, play: boolean) => void;
  loopSegmentId: number | undefined; toggleLoop: (segment: Segment) => void;
  save: (id: number, text: string) => Promise<void>; setNotice: (notice: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<number>();
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [splitWords, setSplitWords] = useState(true);
  const [showKana, setShowKana] = useState(true);
  const [readingError, setReadingError] = useState("");
  const [readingAttempt, setReadingAttempt] = useState(0);
  const [reading, setReading] = useState<{
    segments: Segment[];
    byId: Map<number, { text: string; tokens: ReadingToken[] }>;
  }>();
  const exports = useRef<HTMLDetailsElement>(null);
  const editable = job.status === "completed";
  const term = query.trim().toLocaleLowerCase();
  const transcript = job.segments;
  const segments = transcript.filter((segment) => segment.text.toLocaleLowerCase().includes(term));
  const showReading = splitWords || showKana;
  const loadingReading = showReading && transcript.length > 0 && reading?.segments !== transcript;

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
    {segments.length ? <ol className="segments">
      {segments.map((segment) => {
        const analysis = showReading ? reading?.byId.get(segment.id) : undefined;
        const looping = loopSegmentId === segment.id;
        const highlighted = loopSegmentId === undefined ? time >= segment.start && time < segment.end : looping;
        return <li key={segment.id} className={cn("segment", highlighted && "active-segment")}>
          <div className="segment-timing">
            <button type="button" className="timestamp" onClick={() => seek(segment.start, true)}
              disabled={!job.audioAvailable} aria-label={`播放 ${clock(segment.start)}`}>
              <Play size={13} /> <span>{clock(segment.start)} – {clock(segment.end)}</span>
            </button>
            <Button className="segment-loop" variant="ghost" size="icon" disabled={!job.audioAvailable}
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
            tokens={analysis?.text === segment.text ? analysis.tokens : undefined} />}
          {editable && editing !== segment.id && <Button variant="ghost" size="icon" aria-label="编辑片段"
            title="编辑片段" disabled={saving} onClick={() => { setEditing(segment.id); setDraft(segment.text); }}>
            <Pencil size={15} />
          </Button>}
        </li>;
      })}
    </ol> : <div className="list-empty">{term ? "没有匹配的片段。" : "音轨中没有识别出语音片段。"}</div>}
  </Card>;
}
