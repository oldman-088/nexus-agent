import type { AgentSpec } from "../backend/api/schemas";
import { TEMPLATE_COLORS } from "./avatarColors";

export const TEMPLATE_IDS = ["blank", "manager", "coder", "reviewer", "researcher", "writer", "analyst", "operator", "architect", "frontend", "backend", "osint", "security", "designer", "qa", "devops"] as const;
export type TemplateId = (typeof TEMPLATE_IDS)[number];

export interface AgentTemplate {
  id: TemplateId;
  color: string;
  /** Tools wanted by this kind of agent. Only the ones this installation has are applied. */
  tools: string[];
  limits: Partial<AgentSpec["limits"]>;
}

export const AGENT_TEMPLATES: Record<TemplateId, AgentTemplate> = {
  blank: { id: "blank", color: TEMPLATE_COLORS.blank, tools: [], limits: {} },
  manager: { id: "manager", color: TEMPLATE_COLORS.manager, tools: ["todo_update"], limits: { max_steps: 30, max_tool_calls: 30 } },
  coder: {
    id: "coder",
    color: TEMPLATE_COLORS.coder,
    tools: ["file_read", "file_write", "python_exec", "shell", "git_commit", "todo_update"],
    limits: { max_steps: 50, max_tool_calls: 60, timeout_s: 3600 },
  },
  reviewer: { id: "reviewer", color: TEMPLATE_COLORS.reviewer, tools: ["file_read", "todo_update"], limits: { max_steps: 30, max_tool_calls: 30 } },
  researcher: { id: "researcher", color: TEMPLATE_COLORS.researcher, tools: ["http_get", "current_time", "calculator"], limits: { max_steps: 30, max_tool_calls: 40 } },
  writer: { id: "writer", color: TEMPLATE_COLORS.writer, tools: ["file_write"], limits: { max_steps: 20, max_tool_calls: 20 } },
  analyst: {
    id: "analyst",
    color: TEMPLATE_COLORS.analyst,
    tools: ["file_read", "file_write", "python_exec", "calculator"],
    limits: { max_steps: 40, max_tool_calls: 50, timeout_s: 1800 },
  },
  operator: {
    id: "operator",
    color: TEMPLATE_COLORS.operator,
    tools: ["file_read", "file_write", "shell", "todo_update"],
    limits: { max_steps: 40, max_tool_calls: 50, timeout_s: 1800 },
  },
  architect: { id: "architect", color: TEMPLATE_COLORS.architect, tools: ["file_read", "file_write", "todo_update"], limits: { max_steps: 30, max_tool_calls: 30 } },
  frontend: { id: "frontend", color: TEMPLATE_COLORS.frontend, tools: ["file_read", "file_write", "python_exec", "shell", "git_commit", "todo_update"], limits: { max_steps: 50, max_tool_calls: 60, timeout_s: 3600 } },
  backend: { id: "backend", color: TEMPLATE_COLORS.backend, tools: ["file_read", "file_write", "python_exec", "shell", "git_commit", "todo_update"], limits: { max_steps: 50, max_tool_calls: 60, timeout_s: 3600 } },
  osint: { id: "osint", color: TEMPLATE_COLORS.osint, tools: ["http_get", "current_time", "file_write"], limits: { max_steps: 30, max_tool_calls: 40 } },
  security: { id: "security", color: TEMPLATE_COLORS.security, tools: ["file_read", "todo_update"], limits: { max_steps: 30, max_tool_calls: 30 } },
  designer: { id: "designer", color: TEMPLATE_COLORS.designer, tools: ["file_write"], limits: { max_steps: 20, max_tool_calls: 20 } },
  qa: { id: "qa", color: TEMPLATE_COLORS.qa, tools: ["file_read", "python_exec", "shell", "todo_update"], limits: { max_steps: 40, max_tool_calls: 50, timeout_s: 1800 } },
  devops: { id: "devops", color: TEMPLATE_COLORS.devops, tools: ["file_read", "file_write", "shell", "todo_update"], limits: { max_steps: 40, max_tool_calls: 50, timeout_s: 1800 } },
};

/** A kind of team: which template fills the manager, the workers and the reviewer. */
export interface TeamProfile {
  id: string;
  manager: TemplateId;
  worker: TemplateId;
  reviewer: TemplateId;
  worker_role: string;
}

export const FALLBACK_PROFILES: TeamProfile[] = [
  { id: "software", manager: "manager", worker: "coder", reviewer: "reviewer", worker_role: "coder" },
  { id: "research", manager: "manager", worker: "researcher", reviewer: "reviewer", worker_role: "researcher" },
  { id: "analysis", manager: "manager", worker: "analyst", reviewer: "reviewer", worker_role: "analyst" },
  { id: "automation", manager: "manager", worker: "operator", reviewer: "reviewer", worker_role: "operator" },
  { id: "frontend", manager: "manager", worker: "frontend", reviewer: "reviewer", worker_role: "frontend" },
  { id: "backend", manager: "manager", worker: "backend", reviewer: "reviewer", worker_role: "backend" },
  { id: "osint", manager: "manager", worker: "osint", reviewer: "reviewer", worker_role: "osint" },
  { id: "cybersecurity", manager: "manager", worker: "security", reviewer: "reviewer", worker_role: "cybersecurity" },
  { id: "design", manager: "manager", worker: "designer", reviewer: "reviewer", worker_role: "designer" },
  { id: "qa", manager: "manager", worker: "qa", reviewer: "reviewer", worker_role: "qa" },
  { id: "devops", manager: "manager", worker: "devops", reviewer: "reviewer", worker_role: "devops" },
  { id: "writing", manager: "manager", worker: "writer", reviewer: "reviewer", worker_role: "writer" },
  { id: "architecture", manager: "manager", worker: "architect", reviewer: "reviewer", worker_role: "architect" },
];

/** Tools that act inside a run's sandbox workspace. Without Docker they fail with "sandbox_unavailable". */
const SANDBOX_TOOLS = ["file_read", "file_write", "file_list", "python_exec", "shell", "git_commit", "artifact_save", "todo_update"];

export const needsSandbox = (template: AgentTemplate): boolean => template.tools.some((t) => SANDBOX_TOOLS.includes(t));

export interface TemplateCatalog {
  templates: Record<TemplateId, AgentTemplate>;
  profiles: TeamProfile[];
}

export interface RemoteCatalog {
  templates: Array<{ id: string; color: string; tools: string[]; limits: Record<string, number> }>;
  team_profiles: Array<{ id: string; manager: string; worker: string; reviewer: string; worker_role: string }>;
}

const isTemplateId = (id: string): id is TemplateId => (TEMPLATE_IDS as readonly string[]).includes(id);

/**
 * The backend is the source of truth for tools, limits, colour and team profiles; the built-in copy above is used when it
 * is unreachable and for anything it does not know. Templates the interface has no translations for are ignored.
 */
export function mergeCatalog(remote: RemoteCatalog | undefined): TemplateCatalog {
  const templates = { ...AGENT_TEMPLATES };
  for (const r of remote?.templates ?? []) {
    if (isTemplateId(r.id)) templates[r.id] = { id: r.id, color: r.color, tools: r.tools, limits: r.limits };
  }
  const profiles = (remote?.team_profiles ?? []).flatMap((p) =>
    isTemplateId(p.manager) && isTemplateId(p.worker) && isTemplateId(p.reviewer)
      ? [{ id: p.id, manager: p.manager, worker: p.worker, reviewer: p.reviewer, worker_role: p.worker_role }]
      : [],
  );
  return { templates, profiles: profiles.length > 0 ? profiles : FALLBACK_PROFILES };
}

export interface TemplateText {
  role: string;
  goal: string;
  instructions: string;
}

/**
 * Fills the role, goal, instructions, tools, limits and colour of a spec from a template.
 * The name, the connection and the model are never touched, and unknown tools are dropped.
 */
export function applyTemplate(spec: AgentSpec, template: AgentTemplate, text: TemplateText, availableTools: readonly string[]): AgentSpec {
  const tools = template.tools.filter((name) => availableTools.includes(name));
  return {
    ...spec,
    ...text,
    tools,
    approval_tools: [],
    avatar_color: template.color,
    limits: { ...spec.limits, ...template.limits },
  };
}
