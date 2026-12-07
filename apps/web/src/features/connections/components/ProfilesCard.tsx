import { ExternalLink, Pencil, Plus, Power, Rocket, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Input } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { profileTitle } from "@/features/connections/profileName";
import { toast } from "@/components/ui/Toast";
import {
  useBrowserProfiles,
  useCreateProfile,
  useCloseProfile,
  useDeleteProfile,
  useLaunchProfile,
  useRenameProfile,
  useSetProfileAccount,
  useSetProfileGuard,
  useTabs,
} from "@/features/bridge/api/queries";

export const GUARD_DEFAULT_URL = "https://arena.ai/agent";
export const START_URL = "https://arena.ai/agent";
export const TAMPERMONKEY_STORE_URL = "https://chromewebstore.google.com/detail/tampermonkey/dhdgffkkebhmkfjojejmpbldmpobfkfo";

/** One Chrome profile per agent: its own sign-ins, its own userscript, its own tabs. */
export function ProfilesCard() {
  const { t } = useTranslation();
  const profiles = useBrowserProfiles();
  const tabs = useTabs();
  const create = useCreateProfile();
  const rename = useRenameProfile();
  const setAccount = useSetProfileAccount();
  const remove = useDeleteProfile();
  const launch = useLaunchProfile();
  const close = useCloseProfile();
  const guard = useSetProfileGuard();
  const [name, setName] = useState("");

  const tabTitle = (tabId: string): string => {
    const tab = tabs.data?.find((x) => x.tab_id === tabId);
    return tab ? tab.page_title || tab.adapter_id : tabId;
  };

  const open = (id: string, url: string | null) =>
    launch.mutate(
      { id, url },
      {
        onSuccess: (r) => toast(r.error ? "danger" : "info", r.error ? t("live.chromeNotFound") : t("live.launched")),
        onError: (e) => toast("danger", e.message),
      },
    );

  const openAll = async () => {
    const targets = (profiles.data?.profiles ?? []).filter((p) => !p.running);
    if (targets.length === 0) {
      toast("info", t("profiles.allRunning"));
      return;
    }
    const results = await Promise.allSettled(targets.map((p) => launch.mutateAsync({ id: p.id, url: START_URL })));
    const failed = results.filter((r) => r.status === "rejected" || (r.status === "fulfilled" && r.value.error)).length;
    toast(failed ? "danger" : "success", failed ? t("profiles.openAllFailed", { count: failed }) : t("profiles.openedAll", { count: targets.length }));
  };

  const submit = () => {
    const value = name.trim();
    if (!value) return;
    create.mutate(value, {
      onSuccess: () => {
        setName("");
        toast("success", t("profiles.created"));
      },
      onError: (e) => toast("danger", e.message),
    });
  };

  return (
    <Card aria-labelledby="profiles-title">
      <CardHeader id="profiles-title" title={t("profiles.title")} description={t("profiles.description")} />
      <CardBody className="flex flex-col gap-4">
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <Input
            aria-label={t("profiles.nameLabel")}
            placeholder={t("profiles.namePlaceholder")}
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={40}
            className="max-w-xs"
            data-testid="profile-name"
          />
          <Button type="submit" variant="primary" disabled={!name.trim() || create.isPending} data-testid="profile-create">
            <Plus className="size-4" aria-hidden="true" />
            {t("profiles.create")}
          </Button>
          <Button
            type="button"
            onClick={() => void openAll()}
            disabled={launch.isPending || !profiles.data || profiles.data.profiles.length === 0}
            data-testid="profile-open-all"
          >
            <Rocket className="size-4" aria-hidden="true" />
            {t("profiles.openAll")}
          </Button>
        </form>

        {profiles.isPending ? (
          <LoadingRows rows={2} />
        ) : profiles.isError ? (
          <ErrorState message={t("errors.bridgeUnreachable")} offline onRetry={() => void profiles.refetch()} />
        ) : profiles.data.profiles.length === 0 ? (
          <EmptyState title={t("profiles.empty")} />
        ) : (
          <>
            {!profiles.data.chrome_found ? <p className="text-sm text-nx-danger">{t("live.chromeNotFound")}</p> : null}
            <ul className="flex flex-col divide-y divide-nx-border" data-testid="profile-list">
              {profiles.data.profiles.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-3 py-3" data-testid="profile-row">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-medium">{profileTitle(t, p)}</p>
                      <Badge tone={p.running ? "success" : "neutral"}>{p.running ? t("profiles.running") : t("profiles.stopped")}</Badge>
                      {p.is_default && p.name === "Default" ? <Badge tone="info">{t("profiles.default")}</Badge> : null}
                    </div>
                    <p className="text-xs text-nx-muted">
                      {t("profiles.port")} <Ltr>{p.port}</Ltr> · {t("profiles.tabs", { count: p.tab_ids.length })}
                      {p.tab_ids.length > 0 ? <> · {p.tab_ids.map(tabTitle).join("، ")}</> : null}
                    </p>
                    <p className="text-xs text-nx-muted" data-testid="profile-account">
                      {t("profiles.account")}: {p.account ? <Ltr>{p.account}</Ltr> : t("profiles.accountNone")}
                    </p>
                    {p.guard.enabled && (p.guard.last_action || p.guard.last_alert) ? (
                      <p className="mt-1 text-xs" data-testid="guard-status">
                        {p.guard.last_alert ? <span className="text-nx-warning">{t(`profiles.guardAlert.${p.guard.last_alert}`, { defaultValue: p.guard.last_alert })}</span> : null}
                        {p.guard.last_alert && p.guard.last_action ? " · " : null}
                        {p.guard.last_action ? <span className="text-nx-muted">{t(`profiles.guardAction.${p.guard.last_action.split(":")[1] ?? ""}`, { defaultValue: p.guard.last_action })}</span> : null}
                      </p>
                    ) : null}
                  </div>
                  <label className="flex items-center gap-2 text-xs" title={t("profiles.guardHelp")}>
                    <input
                      type="checkbox"
                      checked={p.guard.enabled}
                      disabled={guard.isPending}
                      data-testid="profile-guard"
                      onChange={(e) =>
                        guard.mutate(
                          { id: p.id, enabled: e.target.checked, url: p.guard.url || GUARD_DEFAULT_URL },
                          { onError: (err) => toast("danger", err.message) },
                        )
                      }
                    />
                    {t("profiles.guard")}
                  </label>
                  <Button size="sm" variant="primary" onClick={() => open(p.id, p.running ? null : START_URL)} disabled={launch.isPending}>
                    <Rocket className="size-3.5" aria-hidden="true" />
                    {p.running ? t("profiles.newWindow") : t("profiles.open")}
                  </Button>
                  {p.running ? (
                    <Button
                      size="sm"
                      variant="danger"
                      disabled={close.isPending}
                      onClick={() => close.mutate(p.id, { onError: (e) => toast("danger", e.message) })}
                    >
                      <Power className="size-3.5" aria-hidden="true" />
                      {t("profiles.close")}
                    </Button>
                  ) : null}
                  <Button size="sm" onClick={() => open(p.id, TAMPERMONKEY_STORE_URL)} disabled={launch.isPending}>
                    <ExternalLink className="size-3.5" aria-hidden="true" />
                    {t("profiles.installTampermonkey")}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      const next = window.prompt(t("profiles.accountPrompt"), p.account);
                      if (next !== null && next.trim() !== p.account) {
                        setAccount.mutate({ id: p.id, account: next.trim() }, { onError: (e) => toast("danger", e.message) });
                      }
                    }}
                  >
                    {t("profiles.accountEdit")}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={t("profiles.rename")}
                    onClick={() => {
                      const next = window.prompt(t("profiles.renamePrompt"), p.name);
                      if (next && next.trim() && next.trim() !== p.name) {
                        rename.mutate({ id: p.id, name: next.trim() }, { onError: (e) => toast("danger", e.message) });
                      }
                    }}
                  >
                    <Pencil className="size-3.5" aria-hidden="true" />
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    aria-label={t("profiles.remove")}
                    onClick={() => {
                      if (window.confirm(t("profiles.removeConfirm", { name: profileTitle(t, p) }))) {
                        remove.mutate(p.id, { onSuccess: () => toast("success", t("profiles.removed")), onError: (e) => toast("danger", e.message) });
                      }
                    }}
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </Button>
                </li>
              ))}
            </ul>
            <p className="text-xs text-nx-muted">{t("profiles.howTo")}</p>
          </>
        )}
      </CardBody>
    </Card>
  );
}
