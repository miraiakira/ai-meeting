import { notFound } from "next/navigation";
import { Workspace } from "@/components/workspace";

const uuid = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;

export default async function Page({ params, searchParams }: {
  params: Promise<{ view?: string[] }>;
  searchParams: Promise<{ bookmark?: string | string[] }>;
}) {
  const { view = [] } = await params;
  if (!view.length) return <Workspace page="new" />;
  const [section, id] = view;
  if (view.length === 1 && (section === "history" || section === "bookmarks" || section === "models" || section === "settings")) {
    return <Workspace page={section} />;
  }
  if (section === "history" && view.length === 2 && uuid.test(id)) {
    const { bookmark } = await searchParams;
    const bookmarkId = typeof bookmark === "string" && uuid.test(bookmark) ? bookmark.toLowerCase() : undefined;
    return <Workspace key={id} page="detail" jobId={id} bookmarkId={bookmarkId} />;
  }
  notFound();
}
