import { type HTMLAttributes, type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { AudioLines, Captions, Maximize, Pause, Play, Repeat2, Video } from "lucide-react";
import { Alert } from "@/components/workspace";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { type Segment, url } from "@/lib/api";
import { shortTime } from "@/lib/utils";

const LOOP_PADDING = 0.25;

export type LoopRange = { start: number; end: number };

export function loopRange(range: LoopRange, duration: number): LoopRange | undefined {
  const start = Math.max(0, range.start - LOOP_PADDING);
  const end = Math.min(duration, range.end + LOOP_PADDING);
  if (range.start >= duration || end <= start) return;
  return { start, end };
}

export function playMedia(media: HTMLMediaElement, setError: (message: string) => void) {
  void media.play().catch((error: unknown) => {
    if (error instanceof DOMException && error.name === "AbortError") return;
    setError("无法播放媒体，请重试。");
  });
}

export function Player({ path, mediaRef, time, total, setTime, seek, loop, clearLoop, seekBounds, error, setError,
  video, onPlayingChange }: {
  path: string; mediaRef: RefObject<HTMLMediaElement | null>; time: number; total: number;
  setTime: (time: number) => void; seek: (time: number) => void;
  loop: LoopRange | undefined; clearLoop?: () => void; seekBounds?: LoopRange;
  error: string; setError: (error: string) => void;
  video?: { offset: number; segments: Segment[] }; onPlayingChange?: (playing: boolean) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [mediaDuration, setMediaDuration] = useState(0);
  const [showSubtitles, setShowSubtitles] = useState(true);
  const restore = useRef<{ time: number; playing: boolean; speed: number }>(undefined);
  const captions = useRef<{ element: HTMLVideoElement; track: TextTrack }>(undefined);
  const offset = video?.offset ?? 0;
  const segments = video?.segments;

  const bindMedia = useCallback((element: HTMLMediaElement | null) => {
    const previous = mediaRef.current;
    if (!element && previous) {
      restore.current = { time: previous.currentTime - offset, playing: !previous.paused, speed: previous.playbackRate };
      previous.pause();
    }
    mediaRef.current = element;
  }, [offset, mediaRef]);

  useEffect(() => {
    const element = mediaRef.current;
    if (!(element instanceof HTMLVideoElement) || !segments) return;
    if (captions.current?.element !== element) {
      captions.current = { element, track: element.addTextTrack("captions", "日语转写", "ja") };
      captions.current.track.mode = "hidden";
    }
    const { track } = captions.current;
    for (const cue of Array.from(track.cues ?? [])) track.removeCue(cue);
    for (const segment of segments) {
      if (!segment.text.trim() || segment.end <= segment.start) continue;
      const text = segment.text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
      track.addCue(new VTTCue(segment.start + offset, segment.end + offset, text));
    }
  }, [offset, mediaRef, segments]);

  useEffect(() => {
    if (segments && captions.current) captions.current.track.mode = showSubtitles ? "showing" : "hidden";
  }, [offset, segments, showSubtitles]);

  const rewindLoop = useCallback((media: HTMLMediaElement, ended = false) => {
    if (!loop || media.seeking || (media.paused && !ended)) return false;
    const end = Math.min(loop.end + offset, Number.isFinite(media.duration) ? media.duration : Infinity);
    if (end <= loop.start + offset || (!ended && media.currentTime < end)) return false;
    media.currentTime = loop.start + offset;
    setTime(loop.start);
    if (ended) playMedia(media, setError);
    return true;
  }, [loop, offset, setError, setTime]);

  useEffect(() => {
    const media = mediaRef.current;
    if (!loop || !playing || !media) return;
    // Check the boundary between timeupdate events while this tab is visible.
    const check = () => {
      if (media.paused) return;
      rewindLoop(media);
      frame = requestAnimationFrame(check);
    };
    let frame = requestAnimationFrame(check);
    return () => cancelAnimationFrame(frame);
  }, [loop, mediaRef, playing, rewindLoop]);

  function updatePlaying(value: boolean) {
    setPlaying(value);
    onPlayingChange?.(value);
  }

  function toggle() {
    const media = mediaRef.current;
    if (!media) return;
    if (!media.paused) media.pause();
    else playMedia(media, setError);
  }

  const mediaProps: HTMLAttributes<HTMLMediaElement> & { src: string; preload: "metadata" } = {
    src: url(`${path}/${video ? "video" : "audio"}`), preload: "metadata",
    onLoadedMetadata: (event) => {
      const media = event.currentTarget;
      setMediaDuration(media.duration);
      const previous = restore.current;
      restore.current = undefined;
      if (previous) {
        media.currentTime = Math.max(0, Math.min(media.duration, previous.time + offset));
        media.playbackRate = previous.speed;
        if (previous.playing) {
          updatePlaying(false);
          playMedia(media, setError);
        }
      }
      setTime(media.currentTime - offset);
    },
    onPlay: () => { updatePlaying(true); setError(""); },
    onPause: () => updatePlaying(false),
    onEnded: (event) => { if (!rewindLoop(event.currentTarget, true)) updatePlaying(false); },
    onTimeUpdate: (event) => {
      const media = event.currentTarget;
      if (!rewindLoop(media)) setTime(media.currentTime - offset);
    },
    onError: () => { updatePlaying(false); setError(video ? "无法读取播放视频。" : "无法读取播放音轨。"); },
  };
  const min = seekBounds?.start ?? 0;
  const max = seekBounds?.end ?? (video && Number.isFinite(mediaDuration) ? mediaDuration || total + offset : total);

  return <Card className="audio-card" id="playback" tabIndex={-1}>
    <div className="card-heading">
      <span className="section-icon">{video ? <Video size={19} /> : <AudioLines size={19} />}</span>
      <h2>{video ? "播放视频" : "播放音轨"}</h2>
      {loop && clearLoop && <Button className="stop-loop" variant="outline" size="sm" onClick={clearLoop}>
        <Repeat2 size={15} /> 结束循环
      </Button>}
    </div>
    {video ? <video {...mediaProps} ref={bindMedia} className="transcription-video" playsInline aria-label="原始视频" />
      : <audio {...mediaProps} ref={bindMedia} />}
    <div className="audio-controls">
      <Button size="icon" className="play-button" aria-label={playing ? "暂停" : "播放"} onClick={toggle}>
        {playing ? <Pause size={20} fill="currentColor" /> : <Play size={20} fill="currentColor" />}
      </Button>
      <span className="player-time">{shortTime(time + offset)}</span>
      <input type="range" min={min} max={max || 1} step={0.05} value={Math.max(min, Math.min(max, time + offset))}
        onChange={(event) => seek(Number(event.target.value) - offset)} aria-label="播放进度" />
      <span className="player-time">{shortTime(max)}</span>
      <select aria-label="播放速度" value={speed} onChange={(event) => {
        const value = Number(event.target.value);
        setSpeed(value);
        if (mediaRef.current) mediaRef.current.playbackRate = value;
      }}>
        {[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((value) => <option key={value} value={value}>{value}×</option>)}
      </select>
      {video && <>
        <Button className="caption-toggle" variant="ghost" size="icon" aria-label="日语字幕" aria-pressed={showSubtitles}
          title="日语字幕" disabled={!segments?.length} onClick={() => setShowSubtitles(!showSubtitles)}>
          <Captions size={19} />
        </Button>
        <Button variant="ghost" size="icon" title="全屏" aria-label="全屏" onClick={() => {
          const element = mediaRef.current?.closest(".audio-card");
          if (document.fullscreenElement) void document.exitFullscreen();
          else void element?.requestFullscreen().catch(() => setError("此浏览器无法进入全屏。"));
        }}><Maximize size={17} /></Button>
      </>}
    </div>
    {error && <Alert>{error}</Alert>}
  </Card>;
}
