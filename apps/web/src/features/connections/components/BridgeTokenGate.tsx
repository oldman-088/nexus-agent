import { KeyRound } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { fetchBridgeSetup, useBridgeAuth } from "@/features/bridge/store/bridgeAuth";

/** Shown when no bridge token is known (normal browser, first visit). The desktop app provides it itself. */
export function BridgeTokenGate() {
  const { t } = useTranslation();
  const setToken = useBridgeAuth((s) => s.setToken);
  const [value, setValue] = useState("");
  const [file, setFile] = useState<string | null>(null);
  useEffect(() => {
    void fetchBridgeSetup().then((s) => setFile(s?.token_file ?? null));
  }, []);
  return (
    <Card>
      <CardHeader title={t("gate.title")} description={t("gate.description")} />
      <CardBody>
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (value.trim().length >= 32) setToken(value.trim());
          }}
        >
          <p className="text-sm text-nx-muted">
            {t("gate.where")} <Ltr>{file ?? "~/.nexus/bridge/api-token"}</Ltr>
          </p>
          <p className="text-sm text-nx-muted">
            {t("gate.command")} <Ltr>{file ? `cat "${file}"` : "npm run bridge:token"}</Ltr>
          </p>
          <Field label={t("gate.tokenLabel")}>
            {(id) => <Input id={id} dir="ltr" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} className="font-mono" />}
          </Field>
          <div>
            <Button type="submit" variant="primary" disabled={value.trim().length < 32}>
              <KeyRound className="size-4" aria-hidden="true" />
              {t("gate.save")}
            </Button>
          </div>
        </form>
      </CardBody>
    </Card>
  );
}
