import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { useConfirmTerms } from "@/features/bridge/api/queries";
import type { AdapterInfo } from "@/features/bridge/api/schemas";

/**
 * Real providers stay disabled until the owner confirms that the provider's terms allow this kind of
 * automation. The confirmation is stored with a timestamp. NEXUS does not judge the terms for the owner.
 */
export function TermsNotice({ adapter }: { adapter: AdapterInfo }) {
  const { t } = useTranslation();
  const confirm = useConfirmTerms();
  const [checked, setChecked] = useState(false);
  return (
    <div className="flex flex-col gap-2 rounded-nx-md border border-nx-warning bg-nx-warning-bg p-3 text-sm text-nx-warning">
      <p>{t("terms.notice")}</p>
      <label className="flex items-start gap-2">
        <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} className="mt-1" />
        <span>{t("terms.checkbox", { name: adapter.name })}</span>
      </label>
      <div>
        <Button size="sm" variant="primary" disabled={!checked || confirm.isPending} onClick={() => confirm.mutate({ id: adapter.id, confirmed: true })}>
          {t("terms.confirm")}
        </Button>
      </div>
    </div>
  );
}
