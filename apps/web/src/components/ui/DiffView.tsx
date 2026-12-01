function tone(line: string): string {
  if (line.startsWith("+") && !line.startsWith("+++")) return "bg-nx-success-bg text-nx-success";
  if (line.startsWith("-") && !line.startsWith("---")) return "bg-nx-danger-bg text-nx-danger";
  if (line.startsWith("@@") || line.startsWith("commit ")) return "text-nx-info";
  return "text-nx-muted";
}

/** A unified diff as plain text lines (always left-to-right, never interpreted as markup). */
export function DiffView({ diff, label, testId }: { diff: string; label: string; testId?: string }) {
  return (
    <pre dir="ltr" tabIndex={0} aria-label={label} className="max-h-[50vh] overflow-auto rounded-nx-md border border-nx-border bg-nx-surface-2 py-2 font-mono text-xs" data-testid={testId}>
      {diff.split("\n").map((line, i) => (
        <div key={i} className={`px-2 ${tone(line)}`}>{line || " "}</div>
      ))}
    </pre>
  );
}
