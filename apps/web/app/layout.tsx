import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "拾音 · Kotoba Local",
  description: "在 Mac 上将日语录音转为带时间戳的逐字稿。",
};

const initTheme = `try { const t = localStorage.getItem("kotoba-theme");
if (t === "dark" || t === "light") document.documentElement.dataset.theme = t; } catch {}`;

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="zh-CN" suppressHydrationWarning>
    <head><script dangerouslySetInnerHTML={{ __html: initTheme }} /></head>
    <body>{children}</body>
  </html>;
}
