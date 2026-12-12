import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { useQualitySettings, useSaveQualitySettings, type QualitySettings as Values } from "../backend/api/queries";
import { useSession } from "../backend/store/session";

const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

/** Project-wide gates: required checks, checking the merge result, and listed test values that look like keys. */
export function QualitySettings() {
  const { t } = useTranslation();
  const q = useQualitySettings();
  return (
    <Card aria-labelledby="quality-title">
      <CardHeader id="quality-title" title={t("settings.quality.title")} description={t("settings.quality.help")} />
      <CardBody className="flex flex-col gap-4" data-testid="quality-settings">
        {q.data ? <QualityForm saved={q.data} /> : <p className="text-sm text-nx-muted">{t("common.loading")}</p>}
      </CardBody>
    </Card>
  );
}

function QualityForm({ saved }: { saved: Values }) {
  const { t } = useTranslation();
  const save = useSaveQualitySettings();
  const canEdit = useSession((s) => s.can("settings:write"));
  const [checks, setChecks] = useState(saved.required_checks.join("\n"));
  const [merged, setMerged] = useState(saved.check_merge_result);
  const [fakes, setFakes] = useState(saved.fake_secrets.join("\n"));
  const area = (label: string, hint: string, value: string, set: (v: string) => void, testId: string) => (
    <Field label={t(label)} hint={t(hint)}>
      {(id, described) => (
        <Textarea id={id} dir="ltr" rows={3} aria-describedby={described} className="font-mono text-xs" disabled={!canEdit} value={value} onChange={(e) => set(e.target.value)} data-testid={testId} />
      )}
    </Field>
  );
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(
          { required_checks: lines(checks), check_merge_result: merged, fake_secrets: lines(fakes) },
          {
            onSuccess: () => toast("success", t("common.saved")),
            onError: (err) => toast("danger", err instanceof ApiError ? err.message : t("errors.generic")),
          },
        );
      }}
    >
      {area("settings.quality.checks", "settings.quality.checksHint", checks, setChecks, "quality-checks")}
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" disabled={!canEdit} checked={merged} onChange={(e) => setMerged(e.target.checked)} data-testid="quality-merged" />
        <span>
          {t("settings.quality.merged")}
          <span className="block text-xs text-nx-muted">{t("settings.quality.mergedHint")}</span>
        </span>
      </label>
      {area("settings.quality.fakes", "settings.quality.fakesHint", fakes, setFakes, "quality-fakes")}
      {canEdit ? (
        <Button type="submit" variant="primary" className="self-start" disabled={save.isPending} data-testid="quality-save">
          {t("common.save")}
        </Button>
      ) : (
        <p className="text-xs text-nx-muted">{t("settings.needAdmin")}</p>
      )}
    </form>
  );
}
