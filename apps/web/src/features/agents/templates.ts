import type { AgentSpec } from "../backend/api/schemas";
import { TEMPLATE_COLORS } from "./avatarColors";

export const TEMPLATE_IDS = ["blank", "manager", "coder", "reviewer", "researcher", "writer"] as const;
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
};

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
