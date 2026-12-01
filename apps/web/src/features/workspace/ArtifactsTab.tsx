import { Download, Eye } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { formatNumber } from "@/lib/format";
import { type Artifact, artifactBlob, type Workspace } from "./api";

const IMAGE = ["image/png", "image/jpeg", "image/gif", "image/webp"];
const TEXT = /^(text\/|application\/(json|yaml|xml|toml))/;
const PREVIEW_LIMIT = 100_000;

type Preview = { name: string; text?: string; image?: string };

async function download(a: Artifact): Promise<void> {
  const url = URL.createObjectURL(await artifactBlob(a.id));
  const link = document.createElement("a");
  link.href = url;
  link.download = a.name;
  link.click();
  URL.revokeObjectURL(url);
}

/** Results the run published. Previews are inert: text as text, bitmap images as images; nothing else renders. */
export function ArtifactsTab({ workspace }: { workspace: Workspace }) {
  const { t } = useTranslation();
  const [preview, setPreview] = useState<Preview | null>(null);
  useEffect(() => () => { if (preview?.image) URL.revokeObjectURL(preview.image); }, [preview]);
  const fail = (e: unknown): void => toast("danger", e instanceof Error ? e.message : String(e));
  const open = async (a: Artifact): Promise<void> => {
    const blob = await artifactBlob(a.id);
    if (IMAGE.includes(a.content_type)) setPreview({ name: a.name, image: URL.createObjectURL(new Blob([blob], { type: a.content_type })) });
    else setPreview({ name: a.name, text: (await blob.text()).slice(0, PREVIEW_LIMIT) });
  };
  if (workspace.artifacts.length === 0) return <p className="text-sm text-nx-muted">{t("workspace.noArtifacts")}</p>;
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-2" data-testid="artifact-list">
        {workspace.artifacts.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-3 rounded-nx-md border border-nx-border p-3">
            <Ltr>{a.path}</Ltr>
            <span className="text-xs text-nx-muted">{formatNumber(a.size)}</span>
            <span className="flex-1" />
            {IMAGE.includes(a.content_type) || TEXT.test(a.content_type) ? (
              <Button size="sm" onClick={() => void open(a).catch(fail)} data-testid="artifact-preview"><Eye className="size-3.5" aria-hidden="true" />{t("workspace.preview")}</Button>
            ) : null}
            <Button size="sm" variant="primary" onClick={() => void download(a).catch(fail)} data-testid="artifact-download"><Download className="size-3.5" aria-hidden="true" />{t("workspace.download")}</Button>
          </li>
        ))}
      </ul>
      {preview ? (
        preview.image ? <img src={preview.image} alt={preview.name} className="max-h-[50vh] max-w-full self-start" /> : (
          <pre dir="auto" tabIndex={0} aria-label={preview.name} className="max-h-[50vh] overflow-auto whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-3 font-mono text-xs" data-testid="artifact-content">{preview.text}</pre>
        )
      ) : null}
    </div>
  );
}
