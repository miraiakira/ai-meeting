import { Fragment, memo, type ReactNode } from "react";
import type { ReadingToken } from "@/lib/api";
import { cn } from "@/lib/utils";

type Match = { start: number; end: number };

function searchMatches(text: string, term: string): Match[] {
  if (!term) return [];
  const literal = term.replace(/[\\^$.*+?()[\]{}|]/g, "\\$&");
  return Array.from(text.matchAll(new RegExp(literal, "giu")), (match) => ({
    start: match.index,
    end: match.index + match[0].length,
  }));
}

function markMatches(text: string, matches: Match[], offset = 0) {
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const match of matches) {
    const start = Math.max(0, match.start - offset);
    const end = Math.min(text.length, match.end - offset);
    if (end <= start) continue;
    parts.push(text.slice(cursor, start), <mark key={start}>{text.slice(start, end)}</mark>);
    cursor = end;
  }
  return parts.length ? [...parts, text.slice(cursor)] : text;
}

export const TranscriptText = memo(function TranscriptText({ text, term, tokens, splitWords, showKana, onActivate }: {
  text: string;
  term: string;
  tokens?: ReadingToken[];
  splitWords: boolean;
  showKana: boolean;
  onActivate?: () => void;
}) {
  const matches = searchMatches(text, term);
  let offset = 0;
  const content = tokens ? tokens.map((token) => {
    const start = offset;
    offset += token.text.length;
    const base = markMatches(token.text, matches, start);
    const tokenText = showKana && token.kana
      ? <ruby>{base}<rp>（</rp><rt>{token.kana}</rt><rp>）</rp></ruby>
      : base;
    return splitWords && /[\p{L}\p{N}]/u.test(token.text)
      ? <span className="transcript-word" key={start}>{tokenText}</span>
      : <Fragment key={start}>{tokenText}</Fragment>;
  }) : markMatches(text, matches);
  const className = cn("transcript-line", tokens && showKana && "kana-transcript");
  return onActivate && text
    ? <button type="button" lang="ja" className={className} title="暂停并定位到这句" onClick={onActivate}>
      {content}
    </button>
    : <p lang="ja" className={className}>{content}</p>;
});
