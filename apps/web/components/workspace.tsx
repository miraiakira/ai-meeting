"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type ComponentType, type ReactNode, useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine, ArrowLeft, ArrowRight, AudioLines, Bookmark, Check, ChevronLeft, ChevronRight, CirclePlus,
  Cpu, FileAudio, FileClock, FolderOpen, HardDrive, Headphones, Info, LoaderCircle, Monitor,
  Moon, Plus, Search, Settings2, ShieldCheck, Sun, UploadCloud, X,
} from "lucide-react";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { JobPage } from "@/components/job-page";
import { BookmarksPage } from "@/components/bookmarks-page";
import {
  type Job, type Model, type ModelFiles, type ModelName, type Status, type System,
  api, errorText, modelNames, statusLabels, upload,
} from "@/lib/api";
import { bytes, cn, dateTime, shortTime } from "@/lib/utils";

type Page = "new" | "history" | "bookmarks" | "models" | "settings" | "detail";

const navigation = [
  { page: "new", href: "/", title: "新建转写", icon: CirclePlus },
  { page: "history", href: "/history", title: "转写历史", icon: FileClock },
  { page: "bookmarks", href: "/bookmarks", title: "片段收藏", icon: Bookmark },
  { page: "models", href: "/models", title: "模型管理", icon: Cpu },
  { page: "settings", href: "/settings", title: "系统设置", icon: Settings2 },
] as const;

export function useLocal<T>(path: string, interval?: number) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      try {
        const value = await api<T>(path, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setData(value);
          setError("");
        }
      } catch (error) {
        if (!controller.signal.aborted) setError(errorText(error));
      } finally {
        if (interval && !controller.signal.aborted) timer = setTimeout(load, interval);
      }
    }
    void load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, interval, version]);
  return { data, error, setData, refresh: () => setVersion((current) => current + 1) };
}

export function StatusTag({ status, cancelling }: { status: Status; cancelling?: boolean }) {
  return <span className={cn("pill", `status-${status}`)}><span className="status-dot" />
    {cancelling ? "正在取消" : statusLabels[status]}</span>;
}

function Connection({ online, compact = false }: { online: boolean | undefined; compact?: boolean }) {
  return <span className={cn("connection", compact && "connection-small")}>
    <span className={cn("connection-dot", online && "connection-online")} />
    {online === undefined ? "正在连接" : online ? "本地运行" : "本地服务未连接"}
  </span>;
}

function Identity() {
  return <Link className="identity" href="/" aria-label="拾音首页">
    <span className="brand-mark"><AudioLines size={22} strokeWidth={2.25} /></span>
    <span><strong>拾音</strong><small>Kotoba Local</small></span>
  </Link>;
}

type Theme = "system" | "light" | "dark";
function changeTheme(theme: Theme) {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  localStorage.setItem("kotoba-theme", theme);
  window.dispatchEvent(new Event("kotoba-theme"));
}

function useTheme() {
  const [theme, setTheme] = useState<Theme>("system");
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => {
      const preference = document.documentElement.dataset.theme;
      setTheme(preference === "dark" || preference === "light" ? preference : "system");
      setDark(preference === "dark" || (!preference && system.matches));
    };
    update();
    system.addEventListener("change", update);
    window.addEventListener("kotoba-theme", update);
    return () => {
      system.removeEventListener("change", update);
      window.removeEventListener("kotoba-theme", update);
    };
  }, []);
  return { theme, dark };
}

export function Workspace({ page, jobId, bookmarkId }: { page: Page; jobId?: string; bookmarkId?: string }) {
  const { dark } = useTheme();
  const health = useLocal<{ workerOnline: boolean }>("/health", 3000);
  const online = health.error ? false : health.data?.workerOnline;
  const current = page === "detail" ? "history" : page;
  const label = navigation.find((item) => item.page === current)?.title;
  return <div className="shell">
    <aside className="sidebar">
      <Identity />
      <nav className="sidebar-nav" aria-label="主导航">
        {navigation.map(({ page, href, title, icon: Icon }) => <Link key={page} href={href} title={title}
          aria-current={current === page ? "page" : undefined} className={cn("nav-link", current === page && "nav-current")}>
          <Icon size={19} strokeWidth={1.8} /><span>{title}</span>
        </Link>)}
      </nav>
      <div className="sidebar-foot">
        <span className="sidebar-shield"><ShieldCheck size={17} /></span>
        <span><strong>仅在此 Mac 上处理</strong><small>音频和逐字稿均保存在本机</small></span>
      </div>
    </aside>
    <div className="stage">
      <header className="topbar">
        {page === "detail" ? <Link href="/history" className="breadcrumb"><ArrowLeft size={16} /> {label}</Link>
          : <span className="breadcrumb">{label}</span>}
        <div className="top-actions">
          <Connection online={online} compact />
          <Button variant="ghost" size="icon" aria-label={dark ? "切换浅色模式" : "切换深色模式"}
            title={dark ? "切换浅色模式" : "切换深色模式"} onClick={() => changeTheme(dark ? "light" : "dark")}>
            {dark ? <Sun size={18} /> : <Moon size={18} />}
          </Button>
        </div>
      </header>
      <main className="content">
        {page === "new" && <NewPage online={online} />}
        {page === "history" && <HistoryPage />}
        {page === "bookmarks" && <BookmarksPage />}
        {page === "detail" && jobId && <JobPage id={jobId} bookmarkId={bookmarkId} />}
        {page === "models" && <ModelsPage />}
        {page === "settings" && <SettingsPage />}
      </main>
    </div>
  </div>;
}

export function PageHead({ title, description, action, icon: Icon }: {
  title: string; description?: string; action?: ReactNode; icon?: ComponentType<{ size?: number }>;
}) {
  return <div className="page-head">
    <div className="page-head-title">
      {Icon && <span className="head-icon"><Icon size={27} /></span>}
      <div><h1>{title}</h1>{description && <p>{description}</p>}</div>
    </div>
    {action}
  </div>;
}

export function Alert({ children }: { children: ReactNode }) {
  return <div className="alert" role="alert"><Info size={17} /> <span>{children}</span></div>;
}

function ModelTag({ model }: { model?: ModelFiles & { loaded?: boolean } }) {
  const text = !model ? "正在读取" : model.loaded ? "已加载" : model.verified ? "可用"
    : model.downloadState === "downloading" ? "下载中" : "待下载";
  return <span className={cn("pill", (model?.verified || model?.loaded) ? "status-completed" : "status-pending")}>
    <span className="status-dot" />{text}</span>;
}

function NewPage({ online }: { online: boolean | undefined }) {
  const model = useLocal<Model>("/models", 2200);
  const recent = useLocal<Job[]>("/transcriptions?limit=5", 3000);
  return <>
    <PageHead title="新建转写" description="导入日语录音或视频，生成带时间戳的逐字稿。" />
    <div className="dashboard-grid">
      <Importer model={model.data} online={online} />
      <div className="dashboard-side">
        <Card className="model-summary">
          <div className="card-heading"><span className="section-icon"><Cpu size={18} /></span><h2>识别模型</h2></div>
          <div className="model-label"><strong>Kotoba-Whisper v2.0</strong><ModelTag model={model.data} /></div>
          <div className="model-label"><strong>Ruby-ASR 1.7B</strong><ModelTag model={model.data?.ruby} /></div>
          <Link className="card-link" href="/models">管理模型 <ArrowRight size={15} /></Link>
        </Card>
        <Card className="runtime-card">
          <div className="card-heading"><span className="section-icon"><ShieldCheck size={18} /></span><h2>本地运行</h2></div>
          <div className="runtime-line"><span>识别服务</span><Connection online={online} compact /></div>
          <div className="runtime-line"><span>识别语言</span><strong>日语 <span lang="ja">日本語</span></strong></div>
        </Card>
      </div>
    </div>
    <Card className="recent-card">
      <div className="list-heading"><h2>最近转写</h2>
        <Link className="card-link" href="/history">查看全部 <ChevronRight size={16} /></Link>
      </div>
      {recent.error ? <Alert>{recent.error}</Alert> : <JobList jobs={recent.data} />}
    </Card>
  </>;
}

const extension = /\.(mp3|m4a|wav|aac|flac|mp4|mov|webm)$/i;

function Importer({ model, online }: { model: Model | undefined; online: boolean | undefined }) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const depth = useRef(0);
  const [dragging, setDragging] = useState(false);
  const [file, setFile] = useState<File>();
  const [chosenModel, setChosenModel] = useState<ModelName>();
  const [vocabulary, setVocabulary] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState("");
  const busy = progress !== null;
  const selected = chosenModel ?? model?.defaultModel;
  const ready = (selected === "ruby-asr-1.7b" ? model?.ruby : model)?.verified;
  function choose(value: File | undefined) {
    if (!value || busy) return;
    if (!extension.test(value.name)) {
      setError("请选择受支持的音频或视频格式。");
      return;
    }
    setFile(value);
    setError("");
  }
  async function submit() {
    if (!file || !selected || busy || !ready || !online) return;
    setProgress(0);
    setError("");
    try {
      const job = await upload(file, selected, vocabulary, setProgress);
      router.push(`/history/${job.id}`);
    } catch (err) {
      setError(errorText(err));
      setProgress(null);
    }
  }

  return <Card className="import-card">
    <div className="card-heading"><span className="section-icon"><UploadCloud size={19} /></span><h2>导入文件</h2></div>
    <input ref={input} type="file" hidden accept=".mp3,.m4a,.wav,.aac,.flac,.mp4,.mov,.webm"
      aria-label="选择音频或视频" onChange={(event) => {
        choose(event.currentTarget.files?.[0]); event.currentTarget.value = "";
      }} />
    <div className={cn("drop-zone", dragging && "drop-active")}
      onDragEnter={(event) => { event.preventDefault(); depth.current++; if (!busy) setDragging(true); }}
      onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = busy ? "none" : "copy"; }}
      onDragLeave={(event) => { event.preventDefault(); if (--depth.current <= 0) setDragging(false); }}
      onDrop={(event) => { event.preventDefault(); depth.current = 0; setDragging(false); choose(event.dataTransfer.files[0]); }}>
      {file ? <>
        <span className="upload-icon"><FileAudio size={30} strokeWidth={1.65} /></span>
        <strong className="selected-name">{file.name}</strong>
        <p>{bytes(file.size)} <span className="bullet">·</span> {file.name.match(extension)?.[1].toUpperCase()}</p>
        <div className="upload-actions">
          <Button onClick={submit} disabled={busy || !ready || !online}>
            {busy ? <LoaderCircle size={16} className="spin" /> : <AudioLines size={16} />}
            {progress === null ? "开始转写" : progress < 1 ? `正在导入 ${Math.round(progress * 100)}%` : "正在检查音轨"}
          </Button>
          {!busy && <Button variant="outline" size="icon" title="移除文件" aria-label="移除文件"
            onClick={() => { setFile(undefined); setError(""); }}><X size={17} /></Button>}
        </div>
      </> : <>
        <span className="upload-icon"><AudioLines size={31} strokeWidth={1.65} /></span>
        <strong>{dragging ? "松开鼠标导入文件" : "拖放音频或视频到这里"}</strong>
        <p>MP3、M4A、WAV、AAC、FLAC、MP4、MOV、WebM</p>
        <Button onClick={() => input.current?.click()}><FolderOpen size={17} /> 选择文件</Button>
      </>}
    </div>
    <div className="import-model">
      <label htmlFor="recognition-model">识别模型</label>
      <select id="recognition-model" value={selected ?? ""} disabled={busy || !selected}
        onChange={(event) => setChosenModel(event.target.value as ModelName)}>
        {!selected && <option value="">正在读取模型</option>}
        {Object.entries(modelNames).map(([name, label]) => <option value={name} key={name}>{label}</option>)}
      </select>
      {!busy && model && !ready && <Link href="/models" className="card-link">前往模型管理 <ArrowRight size={14} /></Link>}
    </div>
    {file && <details className="import-vocabulary">
      <summary>专有名词与校正（选填）</summary>
      <label htmlFor="vocabulary">每行可填写一个人名或术语，或用「误写→正确写法」添加精确校正。</label>
      <textarea id="vocabulary" rows={3} maxLength={200} disabled={busy} lang="ja"
        value={vocabulary} onChange={(event) => setVocabulary(event.target.value)}
        placeholder={"Claude Code\n藤井風邪→藤井風"} />
    </details>}
    <div className="import-caption"><Info size={14} /> 视频会自动提取音轨，原文件保留在本地。</div>
    {error && <Alert>{error}</Alert>}
  </Card>;
}

function JobList({ jobs, filtered = false }: { jobs?: Job[]; filtered?: boolean }) {
  if (!jobs) return <div className="list-empty"><LoaderCircle className="spin" size={22} /><span>正在读取转写记录</span></div>;
  if (!jobs.length) return <div className="list-empty">
    <span className="empty-icon">{filtered ? <Search size={22} /> : <FileClock size={23} />}</span>
    <strong>{filtered ? "没有匹配的记录" : "还没有转写记录"}</strong>
    <span>{filtered ? "试试其他文件名关键词。" : "导入文件后，转写记录会显示在这里。"}</span>
  </div>;
  return <ul className="jobs">
    {jobs.map((job) => <li key={job.id}>
      <Link href={`/history/${job.id}`} className="job-row">
        <span className="file-icon"><FileAudio size={19} /></span>
        <span className="file-summary"><strong>{job.fileName}</strong>
          <small>{job.mediaFormat} <span className="bullet">·</span> {bytes(job.fileSize)}
            <span className="bullet">·</span> {shortTime(job.duration)}</small>
        </span>
        <span className="job-date">{dateTime(job.createdAt)}</span>
        <StatusTag status={job.status} cancelling={job.cancelRequested} />
        <ChevronRight size={16} className="job-chevron" />
      </Link>
    </li>)}
  </ul>;
}

function HistoryPage() {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const pageSize = 25;
  const jobs = useLocal<Job[]>(`/transcriptions?q=${encodeURIComponent(query.trim())}&limit=${pageSize + 1}&offset=${page * pageSize}`, 3000);
  return <>
    <PageHead title="转写历史" description="查找并管理保存在这台 Mac 上的逐字稿。"
      action={<Link href="/" className={buttonVariants()}><Plus size={17} /> 新建转写</Link>} />
    <Card className="history-card">
      <div className="list-heading"><label className="search-field">
        <Search size={17} /><input value={query} onChange={(event) => { setQuery(event.target.value); setPage(0); }}
          placeholder="搜索文件名称" aria-label="搜索文件名称" />
        {query && <button type="button" aria-label="清除搜索" onClick={() => { setQuery(""); setPage(0); }}><X size={15} /></button>}
      </label></div>
      {jobs.error ? <Alert>{jobs.error}</Alert> : <JobList jobs={jobs.data?.slice(0, pageSize)} filtered={Boolean(query)} />}
      {(page > 0 || (jobs.data?.length ?? 0) > pageSize) && <div className="pagination">
        <Button variant="outline" size="sm" disabled={!page} onClick={() => setPage(page - 1)}><ChevronLeft size={15} /> 上一页</Button>
        <span>第 {page + 1} 页</span>
        <Button variant="outline" size="sm" disabled={(jobs.data?.length ?? 0) <= pageSize}
          onClick={() => setPage(page + 1)}>下一页 <ChevronRight size={15} /></Button>
      </div>}
    </Card>
  </>;
}

const modelActions = { download: "下载模型", check: "检查完整性", load: "加载模型", unload: "卸载模型" };

function ModelsPage() {
  const model = useLocal<Model>("/models", 1500);
  const system = useLocal<System>("/system/info");
  const [action, setAction] = useState<string>();
  const [error, setError] = useState("");
  const data = model.data;
  const busy = Boolean(action || data?.operation || data?.downloadState === "downloading");
  async function run(name: keyof typeof modelActions | "ruby/download") {
    setAction(name);
    setError("");
    try {
      await api(`/models/${name}`, { method: "POST" });
      model.refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setAction(undefined);
    }
  }

  return <>
    <PageHead title="模型管理" description="下载、校验并管理本地推理模型。" />
    <Card className="model-detail">
      <div className="model-header"><span className="head-icon"><Cpu size={26} /></span>
        <div><h2>Kotoba-Whisper v2.0</h2><p>日语语音识别 · 社区 MLX 转换版</p></div><ModelTag model={data} />
      </div>
      {data && <>
        <dl className="property-list">
          <div><dt>模型来源</dt><dd><a className="card-link" href={data.source} target="_blank" rel="noreferrer">Hugging Face <ArrowRight size={14} /></a></dd></div>
          <div><dt>本地路径</dt><dd className="path-text">{data.path}</dd></div>
          <div><dt>文件大小</dt><dd>{data.verified ? bytes(data.expectedBytes) : `${bytes(data.downloadedBytes)} / ${bytes(data.expectedBytes)}`}</dd></div>
          <div><dt>完整性</dt><dd>{data.verified ? "已通过校验" : "尚未通过校验"}</dd></div>
          <div><dt>内存状态</dt><dd>{data.loaded ? "已加载" : "未加载"}</dd></div>
          <div><dt>推理设备</dt><dd>{data.device}</dd></div>
          <div><dt>芯片</dt><dd>{system.data?.chip || "—"}</dd></div>
          <div><dt>物理内存</dt><dd>{system.data?.memory || "—"}</dd></div>
        </dl>
        {((data.operation && data.operation !== "ruby-dl") || data.downloadState === "downloading") && <div className="model-progress" aria-live="polite">
          <LoaderCircle size={16} className="spin" />
          <span>{data.operation ? modelActions[data.operation as keyof typeof modelActions] : "下载模型"} · {data.operation && !data.operationRunning ? "排队中" : "进行中"}</span>
          {data.downloadState === "downloading" && <progress max={data.expectedBytes} value={data.downloadedBytes} />}
        </div>}
        <div className="button-row">
          <Button disabled={busy || !data.workerOnline || data.verified} onClick={() => void run("download")}><ArrowDownToLine size={16} /> 下载模型</Button>
          <Button variant="outline" disabled={busy || !data.workerOnline} onClick={() => void run("check")}><ShieldCheck size={16} /> 检查完整性</Button>
          <Button variant="outline" disabled={busy || !data.workerOnline || !data.verified || !data.mlxSupported}
            onClick={() => void run(data.loaded ? "unload" : "load")}>{data.loaded ? "卸载模型" : "加载模型"}</Button>
        </div>
      </>}
      {!data && !model.error && <div className="loading"><LoaderCircle size={17} className="spin" /> 正在读取模型状态</div>}
      {(error || model.error || data?.operationError || data?.downloadError) &&
        <Alert>{error || model.error || data?.operationError || data?.downloadError}</Alert>}
    </Card>
    {data?.ruby && <Card className="model-detail">
      <div className="model-header"><span className="head-icon"><Cpu size={26} /></span>
        <div><h2>Ruby-ASR 1.7B</h2><p>Verbatim 版 · 原生假名注音 · Qwen3 时间对齐</p></div>
        <ModelTag model={data.ruby} />
      </div>
      <dl className="property-list">
        <div><dt>模型来源</dt><dd><a className="card-link" href={data.ruby.source} target="_blank" rel="noreferrer">Hugging Face <ArrowRight size={14} /></a></dd></div>
        <div><dt>文件大小（含对齐模型）</dt><dd>{data.ruby.verified ? bytes(data.ruby.expectedBytes)
          : `${bytes(data.ruby.downloadedBytes)} / ${bytes(data.ruby.expectedBytes)}`}</dd></div>
        <div><dt>推理设备</dt><dd>{data.ruby.device}</dd></div>
      </dl>
      {(data.operation === "ruby-dl" || data.ruby.downloadState === "downloading") && <div className="model-progress" aria-live="polite">
        <LoaderCircle size={16} className="spin" />
        <span>{data.operationRunning ? "正在下载或校验" : "排队中"}</span>
        <progress max={data.ruby.expectedBytes} value={data.ruby.downloadedBytes} />
      </div>}
      <div className="button-row">
        <Button disabled={busy || !data.workerOnline || !data.mlxSupported || data.ruby.verified}
          onClick={() => void run("ruby/download")}><ArrowDownToLine size={16} /> 下载 Ruby-ASR</Button>
      </div>
      {data.ruby.downloadError && !data.ruby.verified && <Alert>{data.ruby.downloadError}</Alert>}
    </Card>}
  </>;
}

function SettingsPage() {
  const system = useLocal<System>("/system/info", 12_000);
  const { theme } = useTheme();
  const data = system.data;
  return <>
    <PageHead title="系统设置" description="调整外观，查看本地运行环境。" />
    <Card className="settings-card">
      <div className="card-heading"><span className="section-icon"><Monitor size={18} /></span><h2>外观</h2></div>
      <div className="theme-options" role="group" aria-label="界面外观">
        {([{ value: "system", label: "跟随系统", icon: Monitor }, { value: "light", label: "浅色", icon: Sun },
          { value: "dark", label: "深色", icon: Moon }] as const).map(({ value, label, icon: Icon }) =>
          <Button key={value} variant="outline" aria-pressed={theme === value} className={cn(theme === value && "theme-selected")}
            onClick={() => changeTheme(value)}><Icon size={17} /> {label} {theme === value && <Check size={14} />}</Button>)}
      </div>
    </Card>
    <Card className="settings-card">
      <div className="card-heading"><span className="section-icon"><HardDrive size={18} /></span><h2>运行环境</h2></div>
      {data ? <dl className="property-list">
        <div><dt>系统</dt><dd>macOS {data.os} · {data.arch}</dd></div>
        <div><dt>芯片</dt><dd>{data.chip}</dd></div>
        <div><dt>物理内存</dt><dd>{data.memory || "—"}</dd></div>
        <div><dt>可用磁盘空间</dt><dd>{bytes(data.diskAvailableBytes)}</dd></div>
        <div><dt>Python</dt><dd>{data.python}</dd></div>
        <div><dt>FFmpeg</dt><dd>{data.ffmpegAvailable ? "可用" : "未安装"}</dd></div>
        <div><dt>本地数据目录</dt><dd className="path-text">{data.dataPath}</dd></div>
        <div><dt>导入上限</dt><dd>{data.maxUploadBytes / 1024 ** 3} GiB / {data.maxDurationHours} 小时</dd></div>
      </dl> : !system.error && <div className="loading"><LoaderCircle size={17} className="spin" /> 正在读取运行环境</div>}
      {system.error && <Alert>{system.error}</Alert>}
    </Card>
    <div className="settings-foot"><Headphones size={16} /> 拾音 · Kotoba Local</div>
  </>;
}
