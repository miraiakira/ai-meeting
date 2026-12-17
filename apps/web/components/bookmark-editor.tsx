import { type FormEvent, useEffect, useRef, useState } from "react";
import { Bookmark, Check, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/workspace";
import { errorText } from "@/lib/api";

export function BookmarkEditor({ text, note, close, save, remove }: {
  text: string; note: string; close: () => void; save: (note: string) => Promise<void>;
  remove?: () => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState(note);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { dialog.current?.showModal(); }, []);

  function dismiss() {
    dialog.current?.close();
    close();
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    await run(() => save(draft));
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      dismiss();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return <dialog className="confirm bookmark-editor" ref={dialog} aria-labelledby="bookmark-title"
    onCancel={(event) => { event.preventDefault(); if (!busy) dismiss(); }}>
    <h2 id="bookmark-title">{remove ? "编辑收藏" : "收藏片段"}</h2>
    {text && <p lang="ja" className="bookmark-quote">{text}</p>}
    <form onSubmit={(event) => void submit(event)}>
      <label htmlFor="bookmark-note">备注（选填）</label>
      <textarea id="bookmark-note" rows={3} maxLength={2000} value={draft} disabled={busy}
        onChange={(event) => setDraft(event.target.value)} autoFocus />
      {error && <Alert>{error}</Alert>}
      <div className="button-row">
        {remove && <Button className="remove-bookmark" variant="ghost" disabled={busy} onClick={() => void run(remove)}>
          <Trash2 size={15} /> 取消收藏
        </Button>}
        <Button variant="outline" disabled={busy} onClick={dismiss}>取消</Button>
        <Button type="submit" disabled={busy}>
          {remove ? <><Check size={15} /> 保存备注</> : <><Bookmark size={15} /> 保存收藏</>}
        </Button>
      </div>
    </form>
  </dialog>;
}
