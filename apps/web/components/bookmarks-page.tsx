"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ArrowUpRight, Bookmark, LoaderCircle, Pencil, Repeat2 } from "lucide-react";
import { type LoopRange, loopRange, playMedia, Player } from "@/components/audio-player";
import { BookmarkEditor } from "@/components/bookmark-editor";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, PageHead, useLocal } from "@/components/workspace";
import { type SavedBookmark, editBookmark, removeBookmark } from "@/lib/api";
import { clock } from "@/lib/utils";

export function BookmarksPage() {
  const { data, error, refresh, setData } = useLocal<SavedBookmark[]>("/bookmarks");
  const [editing, setEditing] = useState<SavedBookmark>();
  const [playback, setPlayback] = useState<{ id: string; range: LoopRange }>();
  const [time, setTime] = useState(0);
  const [playError, setPlayError] = useState("");
  const player = useRef<HTMLMediaElement>(null);

  function toggleLoop(bookmark: SavedBookmark) {
    if (playback?.id === bookmark.id) {
      setPlayback(undefined);
      return;
    }
    const range = loopRange(bookmark, bookmark.duration);
    if (!range) return;
    // Mount the selected audio element while playback still has the click's user activation.
    flushSync(() => {
      setPlayback({ id: bookmark.id, range });
      setPlayError("");
      setTime(range.start);
    });
    const audio = player.current;
    if (audio) {
      audio.currentTime = range.start;
      playMedia(audio, setPlayError);
    }
  }

  return <>
    <PageHead title="片段收藏" icon={Bookmark} />
    <Card className="bookmarks-card">
      {error && <div className="bookmarks-error"><Alert>{error}</Alert>
        <Button variant="outline" size="sm" onClick={refresh}>重试</Button>
      </div>}
      {!data && !error && <div className="list-empty"><LoaderCircle className="spin" size={22} /> 正在读取收藏</div>}
      {data?.length === 0 && <div className="list-empty">
        <span className="empty-icon"><Bookmark size={22} /></span>
        <strong>还没有收藏片段</strong>
        <span>打开一份逐字稿，点击片段旁的书签图标即可收藏。</span>
        <Link className="card-link" href="/history">查看转写历史 <ArrowUpRight size={14} /></Link>
      </div>}
      {Boolean(data?.length) && <ul className="bookmarks">
        {data?.map((bookmark) => {
          const current = playback?.id === bookmark.id ? playback : undefined;
          return <li key={bookmark.id}>
            <div className="bookmark-meta">
              <span>{bookmark.fileName}</span>
              <span>{clock(bookmark.start)} – {clock(bookmark.end)}</span>
            </div>
            {bookmark.text && <p className="bookmark-quote" lang="ja">{bookmark.text}</p>}
            {bookmark.note && <p className="bookmark-note">{bookmark.note}</p>}
            <div className="button-row">
              <Button variant="outline" size="sm" aria-pressed={Boolean(current)}
                disabled={!bookmark.audioAvailable} onClick={() => toggleLoop(bookmark)}>
                <Repeat2 size={15} /> {current ? "停止回听" : "循环回听"}
              </Button>
              <Link className={buttonVariants({ variant: "ghost", size: "sm" })}
                href={`/history/${bookmark.jobId}?bookmark=${bookmark.id}`} scroll={false}>
                查看原文 <ArrowUpRight size={14} />
              </Link>
              <Button variant="ghost" size="sm" onClick={() => setEditing(bookmark)}>
                <Pencil size={14} /> 编辑收藏
              </Button>
            </div>
            {current && <Player path={`/transcriptions/${bookmark.jobId}`} mediaRef={player} time={time}
              total={bookmark.duration} setTime={setTime} loop={current.range} seekBounds={current.range}
              seek={(seconds) => {
                if (player.current) player.current.currentTime = seconds;
                setTime(seconds);
              }} error={playError} setError={setPlayError} />}
          </li>;
        })}
      </ul>}
    </Card>
    {editing && <BookmarkEditor text={editing.text} note={editing.note} close={() => setEditing(undefined)}
      save={async (note) => {
        const updated = await editBookmark(editing.id, note);
        setData((existing) => existing?.map((item) => item.id === updated.id ? { ...item, ...updated } : item));
      }} remove={async () => {
        await removeBookmark(editing.id);
        setPlayback((existing) => existing?.id === editing.id ? undefined : existing);
        setData((existing) => existing?.filter((item) => item.id !== editing.id));
      }} />}
  </>;
}
