import type { TFunction } from "i18next";

/** Profiles named exactly "Manager" or "Worker N" are shown in the interface language; any other name is shown as typed. */
export function profileLabel(t: TFunction, name: string): string {
  if (name === "Manager") return t("profiles.managerName");
  const m = /^Worker (\d+)$/.exec(name);
  return m ? t("profiles.workerName", { n: Number(m[1]) }) : name;
}

/** The bridge's built-in profile reads "main profile" only until the owner gives it a name of its own. */
export function profileTitle(t: TFunction, profile: { name: string; is_default: boolean }): string {
  return profile.is_default && profile.name === "Default" ? t("profiles.defaultName") : profileLabel(t, profile.name);
}
