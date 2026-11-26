import * as RD from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/cn";

/** Focus-trapped dialog that closes on Escape (Radix). */
export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  size = "md",
}: {
  open: boolean;
  onOpenChange(open: boolean): void;
  title: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  size?: "md" | "lg" | "xl";
}) {
  const { t } = useTranslation();
  const width = size === "xl" ? "max-w-6xl" : size === "lg" ? "max-w-3xl" : "max-w-lg";
  return (
    <RD.Root open={open} onOpenChange={onOpenChange}>
      <RD.Portal>
        <RD.Overlay className="fixed inset-0 z-40 bg-nx-overlay" />
        <RD.Content
          onEscapeKeyDown={(e) => {
            // Escape inside a code editor closes the editor's own widgets (find, suggestions), not the dialog.
            if (e.target instanceof Element && e.target.closest(".monaco-editor")) e.preventDefault();
          }}
          className={cn(
            "fixed inset-x-3 top-[4vh] z-50 mx-auto flex max-h-[92vh] flex-col overflow-hidden rounded-nx-lg border border-nx-border bg-nx-surface shadow-nx-md",
            width,
          )}
        >
          <div className="flex items-start justify-between gap-3 border-b border-nx-border px-5 py-4">
            <div>
              <RD.Title className="text-base font-semibold">{title}</RD.Title>
              {description ? <RD.Description className="mt-1 text-sm text-nx-muted">{description}</RD.Description> : <RD.Description className="sr-only">{title}</RD.Description>}
            </div>
            <RD.Close className="rounded-nx-sm p-1 text-nx-muted hover:bg-nx-surface-2" aria-label={t("common.close")}>
              <X className="size-4" aria-hidden="true" />
            </RD.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-auto">{children}</div>
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}
