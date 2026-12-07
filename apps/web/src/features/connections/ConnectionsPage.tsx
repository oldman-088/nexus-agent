import { Cpu, Globe } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { useBridgeAuth } from "@/features/bridge/store/bridgeAuth";
import { PlatformConnectionsCard } from "@/features/platform/PlatformConnectionsCard";
import { AdaptersCard } from "./components/AdaptersCard";
import { BridgeTokenGate } from "./components/BridgeTokenGate";
import { DevicesCard } from "./components/DevicesCard";
import { LinkAgentsCard } from "./components/LinkAgentsCard";
import { ProfilesCard } from "./components/ProfilesCard";
import { ReadinessCard } from "./components/ReadinessCard";
import { TabsCard } from "./components/TabsCard";
import { UncertainCard } from "./components/UncertainCard";
import { useWizard } from "./store/wizard";
import { Wizard } from "./wizard/Wizard";

export function ConnectionsPage() {
  const { t } = useTranslation();
  const token = useBridgeAuth((s) => s.token);
  const startWizard = useWizard((s) => s.start);
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">{t("connections.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("connections.subtitle")}</p>
      </header>

      <div className="grid gap-4 md:grid-cols-2">
        <Card className="border-nx-accent">
          <CardBody className="flex h-full flex-col gap-3">
            <div className="flex items-center gap-2">
              <Globe className="size-5 text-nx-accent" aria-hidden="true" />
              <h2 className="font-semibold">{t("connections.browserTitle")}</h2>
              <Badge tone="success">{t("connections.recommended")}</Badge>
            </div>
            <p className="flex-1 text-sm text-nx-muted">{t("connections.browserBody")}</p>
            <div>
              <Button variant="primary" onClick={startWizard} disabled={!token} data-testid="start-wizard">
                {t("connections.connectBrowser")}
              </Button>
            </div>
          </CardBody>
        </Card>
        <Card aria-disabled="true">
          <CardBody className="flex h-full flex-col gap-3">
            <div className="flex items-center gap-2">
              <Cpu className="size-5 text-nx-muted" aria-hidden="true" />
              <h2 className="font-semibold">{t("connections.localTitle")}</h2>
              <Badge tone="neutral">{t("common.notAvailableYet")}</Badge>
            </div>
            <p className="flex-1 text-sm text-nx-muted">{t("connections.localBody")}</p>
            <div>
              <Button disabled>{t("connections.localAction")}</Button>
            </div>
          </CardBody>
        </Card>
      </div>

      <PlatformConnectionsCard />

      {!token ? (
        <BridgeTokenGate />
      ) : (
        <>
          <ReadinessCard />
          <LinkAgentsCard />
          <UncertainCard />
          <ProfilesCard />
          <TabsCard />
          <DevicesCard />
          <AdaptersCard />
        </>
      )}
      <Wizard />
    </div>
  );
}
