import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import type { AgentSpec } from "../backend/api/schemas";
import { ToolsField } from "./components/ToolsField";

vi.mock("../backend/api/queries", () => ({
  useTools: () => ({ data: [{ name: "browser_read", description: "Read a page", risk: "medium", requires_approval: false }] }),
}));

const spec = { tools: ["browser_read"], approval_tools: [], tool_config: {} } as unknown as AgentSpec;

describe("the domains of the browser tool", () => {
  afterEach(cleanup);
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("are saved on the agent, one per line", () => {
    const onChange = vi.fn();
    render(<ToolsField spec={spec} onChange={onChange} />);
    fireEvent.change(screen.getByTestId("allowed-domains"), { target: { value: "docs.example.com\nhost:8443" } });
    expect(onChange.mock.calls[0]![0].tool_config.browser_read).toEqual({ allowed_domains: ["docs.example.com", "host:8443"] });
  });
});
