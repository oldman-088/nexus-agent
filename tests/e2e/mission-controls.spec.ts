import { backendOf, expect, openApp, test } from "./fixtures";
import { finish, missionStatus, seedTeam, startMission } from "./team";

test("emergency stop from the top bar halts a running mission; clearing it does not restart anything; the owner resumes", async ({ context, bridge }) => {
  test.setTimeout(180_000);
  const backend = backendOf(bridge);
  const seed = await seedTeam(backend, 90);
  const m = await startMission(backend, seed.teamId, "Build a greeting module");
  const app = await openApp(context, bridge, { language: "en", route: `/missions/${m.id}` });
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "running", { timeout: 30_000 });

  await app.getByTestId("emergency-stop").click();
  await expect(app.getByTestId("emergency-dialog")).toBeVisible();
  await app.getByTestId("emergency-confirm").click();
  await expect(app.getByTestId("emergency-banner")).toBeVisible();
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "paused", { timeout: 20_000 });
  await expect(app.getByText("Paused by the emergency stop")).toBeVisible();
  const blocked = await backend.api<{ detail: { code: string } }>("/missions", { method: "POST", body: { team_id: seed.teamId, title: "x", objective: "y" } });
  expect(blocked.status).toBe(423);

  await app.getByTestId("emergency-banner").getByTestId("emergency-clear").click();
  await expect(app.getByTestId("emergency-banner")).toHaveCount(0);
  await app.waitForTimeout(800);
  expect(await missionStatus(backend, m.id)).toBe("paused"); // clearing does not restart anything by itself

  await app.getByTestId("resume-mission").click();
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "running", { timeout: 20_000 });
  expect(await finish(backend, m.id)).toBe("completed");
});

test("a vague objective makes the manager ask, and the owner answers in the UI", async ({ context, bridge }) => {
  const backend = backendOf(bridge);
  const seed = await seedTeam(backend, 20);
  const m = await startMission(backend, seed.teamId, "Build something [ambiguous]", false);
  const app = await openApp(context, bridge, { language: "en", route: `/missions/${m.id}` });
  await expect(app.getByTestId("clarification")).toContainText("Which language should it be written in?", { timeout: 30_000 });
  await app.getByTestId("clarification-answer").fill("Python");
  await app.getByTestId("clarification-send").click();
  await expect(app.getByTestId("plan-approval")).toBeVisible({ timeout: 30_000 });
  await app.getByTestId("approve-plan").click();
  expect(await finish(backend, m.id)).toBe("completed");
});

test("pause, resume and cancel from the mission page", async ({ context, bridge }) => {
  const backend = backendOf(bridge);
  const seed = await seedTeam(backend, 80);
  const m = await startMission(backend, seed.teamId, "Build a greeting module");
  const app = await openApp(context, bridge, { language: "en", route: `/missions/${m.id}` });
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "running", { timeout: 30_000 });
  await app.getByTestId("pause-mission").click();
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "paused");
  await app.getByTestId("resume-mission").click();
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "running");
  app.once("dialog", (d) => void d.accept());
  await app.getByTestId("cancel-mission").click();
  await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "cancelled", { timeout: 20_000 });
  await expect(app.getByTestId("cancel-mission")).toHaveCount(0);
});

test("stopping one agent from its station moves its task to another worker", async ({ context, bridge }) => {
  test.setTimeout(180_000);
  const backend = backendOf(bridge);
  const seed = await seedTeam(backend, 120);
  const m = await startMission(backend, seed.teamId, "Build a greeting module");
  const app = await openApp(context, bridge, { language: "en", route: `/bridge?mission=${m.id}` });
  const coderA = app.locator(`[data-testid="station"][data-agent="${seed.agentIds.coderA}"]`);
  await expect(coderA).toHaveAttribute("data-state", "writing", { timeout: 30_000 });
  await coderA.click();
  await expect(app.getByTestId("focus-dialog")).toContainText("Not reported by this connection"); // usage is shown only if reported
  await app.getByTestId("stop-agent").click();
  await expect(app.getByText(/Stopped\./)).toBeVisible();
  expect(await finish(backend, m.id)).toBe("completed");
  const events = (await backend.api<{ events: Array<{ event_type: string; agent_id: string | null; payload: Record<string, unknown> }> }>(`/runs/${m.run_id}/events?limit=3000`)).data.events;
  const stopped = events.filter((e) => e.event_type === "task.failed" && e.payload.code === "AGENT_STOP");
  expect(stopped).toHaveLength(1);
  expect(stopped[0]!.agent_id).toBe(seed.agentIds.coderA);
});
