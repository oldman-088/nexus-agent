import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { api, apiBlob } from "@/features/backend/api/client";
import { useSession } from "@/features/backend/store/session";

export const DeliverableFilesSchema = z.object({
  mission_id: z.string(),
  ref: z.string(),
  commit: z.string().nullable(),
  merged_changes: z.number(),
  files: z.array(z.object({ path: z.string(), size: z.number() })),
});
export const DeliverableFileSchema = z.object({
  path: z.string(),
  size: z.number(),
  text: z.boolean(),
  too_large: z.boolean(),
  content: z.string().nullable(),
});
export type DeliverableFiles = z.infer<typeof DeliverableFilesSchema>;
export type DeliverableFile = z.infer<typeof DeliverableFileSchema>;

function size(bytes: number, locale: string): string {
  const fmt = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  return bytes < 1024 ? `${fmt.format(bytes)} B` : `${fmt.format(bytes / 1024)} KB`;
}

/** What the mission delivered: only the merged main branch (a worker's unmerged change is never shown here). */
export function DeliverablesView({
  data,
  selected,
  file,
  onSelect,
  onDownload,
  onReport,
  downloading = false,
  failed = false,
}: {
  data: DeliverableFiles;
  selected: string | null;
  file: DeliverableFile | null;
  onSelect: (path: string) => void;
  onDownload: () => void;
  onReport?: () => void;
  downloading?: boolean;
  failed?: boolean;
}) {
  const { t, i18n } = useTranslation();
  return (
    <div className="flex flex-col gap-4" data-testid="deliverables">
      <Card>
        <CardHeader
          title={t("deliverables.title")}
          description={t("deliverables.help", { count: data.merged_changes })}
          actions={
            <div className="flex flex-wrap gap-2">
              {onReport ? (
                <Button onClick={onReport} data-testid="deliverables-report">
                  {t("deliverables.report")}
                </Button>
              ) : null}
              <Button onClick={onDownload} disabled={downloading || data.files.length === 0} data-testid="deliverables-download">
                {t("deliverables.download")}
              </Button>
            </div>
          }
        />
        <CardBody>
          {data.merged_changes === 0 ? <p className="mb-2 text-sm text-nx-muted" data-testid="deliverables-nothing-merged">{t("deliverables.nothingMerged")}</p> : null}
          {failed ? <p role="alert" className="mb-2 text-sm text-nx-danger">{t("deliverables.downloadFailed")}</p> : null}
          <ul className="flex flex-col gap-1" aria-label={t("deliverables.files")}>
            {data.files.map((f) => (
              <li key={f.path}>
                <button
                  type="button"
                  className={`flex w-full justify-between gap-3 rounded-nx-md px-2 py-1 text-start text-sm hover:bg-nx-surface-2 ${selected === f.path ? "bg-nx-surface-2 font-medium" : ""}`}
                  aria-current={selected === f.path ? "true" : undefined}
                  onClick={() => onSelect(f.path)}
                >
                  <span dir="ltr" className="font-mono">{f.path}</span>
                  <span className="text-xs text-nx-muted">{size(f.size, i18n.language)}</span>
                </button>
              </li>
            ))}
          </ul>
        </CardBody>
      </Card>
      {selected && file ? (
        <Card>
          <CardHeader title={file.path} />
          <CardBody>
            {file.too_large ? (
              <p className="text-sm text-nx-muted">{t("deliverables.tooLarge")}</p>
            ) : !file.text || file.content === null ? (
              <p className="text-sm text-nx-muted">{t("deliverables.notText")}</p>
            ) : (
              <pre dir="ltr" className="max-h-[32rem] overflow-auto whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-3 font-mono text-xs" data-testid="deliverable-content">
                {file.content}
              </pre>
            )}
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}

export function DeliverablesTab({ missionId }: { missionId: string }) {
  const signedIn = useSession((s) => s.phase === "signed_in");
  const [selected, setSelected] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [failed, setFailed] = useState(false);
  const list = useQuery({
    queryKey: ["mission", missionId, "files"],
    queryFn: () => api(`/missions/${missionId}/files`, DeliverableFilesSchema),
    enabled: signedIn,
    refetchInterval: 5000,
  });
  const file = useQuery({
    queryKey: ["mission", missionId, "file", selected],
    queryFn: () => api(`/missions/${missionId}/files/${(selected ?? "").split("/").map(encodeURIComponent).join("/")}`, DeliverableFileSchema),
    enabled: signedIn && selected !== null,
  });
  const download = async (path = "files.zip", name = `mission-${missionId}.zip`) => {
    setDownloading(true);
    setFailed(false);
    try {
      const blob = await apiBlob(`/missions/${missionId}/${path}`);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setFailed(true);
    } finally {
      setDownloading(false);
    }
  };
  if (list.isPending || !list.data) return null;
  return (
    <DeliverablesView
      data={list.data}
      selected={selected}
      file={file.data ?? null}
      onSelect={setSelected}
      onDownload={() => void download()}
      onReport={() => void download("report.md", `report-${missionId}.md`)}
      downloading={downloading}
      failed={failed}
    />
  );
}
