import { Send, Square, Users } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Textarea } from "@/components/ui/Field";

export function Composer({
  disabled,
  busy,
  onSend,
  onStop,
  onDelegate,
}: {
  disabled: boolean;
  busy: boolean;
  onSend(text: string): Promise<void> | void;
  onStop(): void;
  /** Set when the chosen agent manages a ready team: the message becomes a mission the manager splits among the team. */
  onDelegate?: (text: string) => Promise<void> | void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const send = async (): Promise<void> => {
    const value = text.trim();
    if (!value || disabled || busy) return;
    setText("");
    await onSend(value);
  };
  const delegate = async (): Promise<void> => {
    const value = text.trim();
    if (!value || disabled || busy || !onDelegate) return;
    setText("");
    await onDelegate(value);
  };
  return (
    <form
      className="flex items-end gap-2 border-t border-nx-border bg-nx-surface p-3"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <label className="sr-only" htmlFor="composer">
        {t("chat.message")}
      </label>
      <Textarea
        id="composer"
        rows={2}
        dir="auto"
        value={text}
        disabled={disabled}
        placeholder={t("chat.placeholder")}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            void send();
          }
        }}
        className="max-h-40 flex-1 resize-none"
        data-testid="composer"
      />
      {onDelegate && !busy ? (
        <Button type="button" variant="secondary" disabled={disabled || !text.trim()} onClick={() => void delegate()} data-testid="delegate">
          <Users className="size-4" aria-hidden="true" />
          {t("chat.delegate")}
        </Button>
      ) : null}
      {busy ? (
        <Button variant="danger" onClick={onStop} data-testid="stop">
          <Square className="size-4" aria-hidden="true" />
          {t("chat.stop")}
        </Button>
      ) : (
        <Button type="submit" variant="primary" disabled={disabled || !text.trim()} data-testid="send">
          <Send className="size-4 nx-flip-rtl" aria-hidden="true" />
          {t("chat.send")}
        </Button>
      )}
    </form>
  );
}
