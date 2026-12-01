import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import { ROOT } from "./bridge";
import { backendOf, expect, openApp, test } from "./fixtures";

type Lang = "ar" | "en";

function tr(lang: Lang, key: string): string {
  const data = JSON.parse(readFileSync(join(ROOT, "apps/web/src/i18n/locales", `${lang}.json`), "utf8")) as Record<string, unknown>;
  const value = key.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], data);
  if (typeof value !== "string") throw new Error(`missing translation ${lang}:${key}`);
  return value;
}

/** Drag from one node's output handle to another node's input handle, as a person would. */
async function link(app: Page, from: string, to: string, branch?: string): Promise<void> {
  const source = branch ? app.getByTestId(`handle-${from}-${branch}`) : app.getByTestId(`node-${from}`).locator(".react-flow__handle.source");
  const target = app.getByTestId(`node-${to}`).locator(".react-flow__handle.target");
  const edges = await app.locator(".react-flow__edge").count();
  await source.hover();
  await app.mouse.down();
  const box = await target.boundingBox();
  if (!box) throw new Error(`no handle on ${to}`);
  await app.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 8 });
  await app.mouse.up();
  await expect(app.locator(".react-flow__edge")).toHaveCount(edges + 1);
}

async function select(app: Page, id: string): Promise<void> {
  await app.getByTestId(`node-${id}`).click();
  await expect(app.getByTestId("config-panel")).toContainText(id);
}

for (const lang of ["en", "ar"] as const) {
  test(`workflow built in the Studio (${lang}): runs, waits for approval across a backend restart, completes, timeline shows each node`, async ({ context, bridge }) => {
    test.setTimeout(180_000);
    const backend = backendOf(bridge);
    const app = await openApp(context, bridge, { language: lang, route: "/workflows" });
    await app.getByTestId("new-workflow").click();
    await expect(app.getByTestId("node-start")).toBeVisible();

    for (const type of ["tool", "human_approval", "end"]) await app.getByTestId(`add-${type}`).click();
    await expect(app.getByTestId("issue-count")).toBeVisible();
    await expect(app.getByTestId("tool-publish")).toBeDisabled();
    await app.getByTestId("tool-layout").click();
    await app.getByTestId("studio-canvas").getByRole("button", { name: tr(lang, "flow.fit") }).click();
    // nodes without connections are laid out side by side; connect them into a chain, then tidy up
    await link(app, "start", "tool");
    await link(app, "tool", "human_approval");
    await link(app, "human_approval", "end", "approved");
    await app.getByTestId("tool-layout").click();
    await app.getByTestId("studio-canvas").getByRole("button", { name: tr(lang, "flow.fit") }).click();

    await select(app, "tool");
    await expect(app.getByTestId("node-tool")).not.toHaveAttribute("data-problems", "0"); // errors are pinned to the node
    await app.getByTestId("config-panel").locator("select").first().selectOption("calculator");
    await app.getByTestId("config-panel").locator("textarea").first().fill('{"expression": "{{input}}"}');
    await select(app, "human_approval");
    await app.getByTestId("field-message").fill("Result: {{tool.result}}");
    await select(app, "end");
    await app.getByTestId("field-output").fill("Approved: {{tool.result}}");
    await expect(app.getByTestId("issue-count")).toHaveCount(0);

    await app.getByTestId("tool-publish").click();
    await expect(app.getByTestId("save-state")).toHaveAttribute("data-dirty", "false");
    await expect(app.getByTestId("test-version").locator("option")).toHaveCount(2);

    await app.getByTestId("test-input").fill("6*7");
    await app.getByTestId("test-version").selectOption("1");
    await app.getByTestId("test-run").click();
    await expect(app.getByTestId("test-approval")).toContainText("Result: 42");
    await expect(app.getByTestId("node-tool")).toHaveAttribute("data-status", "completed");
    await expect(app.getByTestId("node-human_approval")).toHaveAttribute("data-status", "waiting");
    await expect(app.getByTestId("test-status")).toHaveAttribute("data-status", "waiting_approval");

    await backend.stop(false); // the run is paused at the approval while the backend (and its workers) restart
    await backend.start(bridge);
    await expect(app.getByTestId("test-approval")).toBeVisible();
    await app.getByTestId("test-approve").click();
    await expect(app.getByTestId("test-status")).toHaveAttribute("data-status", "completed", { timeout: 30_000 });
    await expect(app.getByTestId("test-output")).toHaveText("Approved: 42");
    await expect(app.getByTestId("node-end")).toHaveAttribute("data-status", "completed");

    await app.getByTestId("open-timeline").click();
    const timeline = app.getByTestId("timeline");
    for (const id of ["start", "tool", "human_approval", "end"]) await expect(timeline.getByRole("button").filter({ hasText: "workflow.node.completed" }).filter({ hasText: id }).first()).toBeVisible();
    await expect(timeline.getByRole("button").filter({ hasText: "approval.requested" })).toHaveCount(1);
  });
}

test("Studio editing: template, undo and redo, copy and paste, context menu, code view, live highlighting of a skipped branch, import", async ({ context, bridge }) => {
  test.setTimeout(180_000);
  const app = await openApp(context, bridge, { language: "en", route: "/workflows" });
  await app.getByTestId("use-condition_route").click();
  const nodes = app.locator(".react-flow__node");
  await expect(nodes).toHaveCount(4);

  await select(app, "high");
  await app.keyboard.press("Control+c");
  await app.keyboard.press("Control+v");
  await expect(app.getByTestId("node-high_2")).toBeVisible();
  await expect(app.getByTestId("issue-count")).toBeVisible();
  await app.getByTestId("tool-undo").click();
  await expect(nodes).toHaveCount(4);
  await app.getByTestId("tool-redo").click();
  await expect(nodes).toHaveCount(5);

  await app.getByTestId("node-high_2").click({ button: "right" });
  await app.getByTestId("menu-delete").click();
  await expect(nodes).toHaveCount(4);

  // multi-select and duplicate with the keyboard
  await app.getByTestId("node-high").click();
  await app.getByTestId("node-normal").click({ modifiers: ["Control"] });
  await app.keyboard.press("Control+d");
  await expect(nodes).toHaveCount(6);
  await app.keyboard.press("Delete");
  await expect(nodes).toHaveCount(4);

  // the code view follows the canvas, and an edit there changes the canvas
  await app.getByTestId("tool-code").click();
  const code = app.getByTestId("code-view");
  await expect(code.locator(".view-lines")).toContainText("schema_version");
  await code.locator(".view-lines").click();
  await app.keyboard.press("Control+a");
  const definition = {
    schema_version: 1,
    nodes: [
      { id: "start", type: "start", config: {}, position: { x: 0, y: 0 } },
      { id: "only", type: "end", config: { output: "from code" }, position: { x: 0, y: 140 } },
    ],
    edges: [{ id: "e", source: "start", target: "only" }],
  };
  await app.keyboard.insertText(JSON.stringify(definition));
  // remove what the editor's bracket auto-closing appended after the cursor
  await app.keyboard.press("Control+Shift+End");
  await app.keyboard.press("Delete");
  await app.getByTestId("tool-code").click();
  await expect(app.getByTestId("node-only")).toBeVisible();
  await expect(nodes).toHaveCount(2);
  await app.getByTestId("tool-undo").click();
  await expect(nodes).toHaveCount(4);

  await app.getByTestId("test-input").fill("urgent: server down");
  await app.getByTestId("test-run").click();
  await expect(app.getByTestId("test-status")).toHaveAttribute("data-status", "completed");
  await expect(app.getByTestId("node-high")).toHaveAttribute("data-status", "completed");
  await expect(app.getByTestId("node-normal")).toHaveAttribute("data-status", "skipped");

  await app.goto("http://127.0.0.1:4173/#/workflows");
  await app.getByTestId("import-file").setInputFiles({ name: "imported.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(definition)) });
  await expect(app.getByTestId("node-only")).toBeVisible();
  const download = app.waitForEvent("download");
  await app.getByTestId("tool-export").selectOption("yaml");
  expect((await download).suggestedFilename()).toBe("imported.yaml");
});
