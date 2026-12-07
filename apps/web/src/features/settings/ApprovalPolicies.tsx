import { useTranslation } from "react-i18next";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Select } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { useApprovalPolicies, useSetApprovalPolicy } from "../backend/api/queries";
import { ApiError } from "../backend/api/client";
import { useSession } from "../backend/store/session";

/** The order shown: merging into main first, because it is the one that changes the repository. */
export const CATEGORIES = ["merge_main", "plan", "tools_low_risk", "tools_high_risk"] as const;

/** Approval policies of the organization, exactly as the backend stores them (human is the default). */
export function ApprovalPolicies() {
  const { t } = useTranslation();
  const q = useApprovalPolicies();
  const save = useSetApprovalPolicy();
  const canEdit = useSession((s) => s.can("settings:write"));
  const data = q.data;
  return (
    <Card aria-labelledby="policies-title">
      <CardHeader id="policies-title" title={t("settings.policies.title")} description={t("settings.policies.help")} />
      <CardBody className="flex flex-col gap-4" data-testid="approval-policies">
        {!data ? <p className="text-sm text-nx-muted">{t("common.loading")}</p> : null}
        {data
          ? CATEGORIES.filter((c) => data.allowed[c]).map((c) => {
              const value = data.policies[c] ?? data.defaults[c] ?? "human";
              return (
                <div key={c} className="flex flex-col gap-1">
                  <Field label={t(`settings.policies.category.${c}`)}>
                    {(id) => (
                      <Select
                        id={id}
                        value={value}
                        disabled={!canEdit || save.isPending}
                        data-testid={`policy-${c}`}
                        onChange={(e) =>
                          save.mutate(
                            { category: c, value: e.target.value },
                            {
                              onSuccess: () => toast("success", t("common.saved")),
                              onError: (err) => toast("danger", err instanceof ApiError ? err.message : t("errors.generic")),
                            },
                          )
                        }
                      >
                        {(data.allowed[c] ?? []).map((v) => (
                          <option key={v} value={v}>{t(`settings.policies.value.${v}`)}</option>
                        ))}
                      </Select>
                    )}
                  </Field>
                  <p className="text-xs text-nx-muted">{t(`settings.policies.hint.${c}.${value}`)}</p>
                  {c === "merge_main" && value === "auto" ? <p role="alert" className="text-xs text-nx-warning" data-testid="auto-merge-warning">{t("settings.policies.autoWarning")}</p> : null}
                </div>
              );
            })
          : null}
        {!canEdit ? <p className="text-xs text-nx-muted">{t("settings.needAdmin")}</p> : null}
      </CardBody>
    </Card>
  );
}
