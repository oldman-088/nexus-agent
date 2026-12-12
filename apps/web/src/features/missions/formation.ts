export interface FormationWorker {
  agentId: string;
  name: string;
  role: string;
  provider: string;
  model: string;
  mock: boolean;
}
export interface Skipped {
  agentId: string;
  name: string;
  reason: string;
}

const list = (v: unknown): Array<Record<string, unknown>> => (Array.isArray(v) ? (v as Array<Record<string, unknown>>) : []);
const str = (v: unknown): string => (typeof v === "string" ? v : "");

/** The recorded outcome of team formation as the page shows it (nothing is derived beyond what the backend stored). */
export function formationView(formed: Record<string, unknown> | null | undefined): {
  workers: FormationWorker[];
  skipped: Skipped[];
  mockWorkers: string[];
} {
  const workers = list(formed?.workers).map((w) => {
    const c = (w.connection && typeof w.connection === "object" ? w.connection : {}) as Record<string, unknown>;
    return { agentId: str(w.agent_id), name: str(w.name), role: str(w.role), provider: str(c.provider), model: str(c.model), mock: c.mock === true };
  });
  const skipped = list(formed?.skipped).map((s) => ({ agentId: str(s.agent_id), name: str(s.name), reason: str(s.reason) }));
  const mockWorkers = Array.isArray(formed?.mock_workers) ? (formed.mock_workers as unknown[]).map(String) : [];
  return { workers, skipped, mockWorkers };
}
