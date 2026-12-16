import { notFound } from "next/navigation";
import { Workspace } from "@/components/workspace";

export default async function Page({ params }: { params: Promise<{ view?: string[] }> }) {
  const { view = [] } = await params;
  if (!view.length) return <Workspace page="new" />;
  const [section, id] = view;
  if (view.length === 1 && (section === "history" || section === "models" || section === "settings")) {
    return <Workspace page={section} />;
  }
  if (section === "history" && view.length === 2 && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(id)) {
    return <Workspace key={id} page="detail" jobId={id} />;
  }
  notFound();
}
