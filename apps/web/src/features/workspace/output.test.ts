import { describe, expect, it } from "vitest";
import { safeTerminalText, transcript } from "./output";

const E = String.fromCharCode(27);
const B = String.fromCharCode(7);

describe("terminal output", () => {
  it("keeps colours and removes every other escape sequence", () => {
    const hostile = `${E}]0;title${B}${E}]8;;http://evil${E}\\link${E}]8;;${E}\\ ${E}[31mred${E}[0m ${E}[2J${E}Pq${E}\\ok\u009b\r`;
    expect(safeTerminalText(hostile)).toBe(`link ${E}[31mred${E}[0m ok`);
  });
  it("shows each command, its output and a failing exit code", () => {
    const text = transcript([{ at: 0, kind: "shell", command: "false\necho", output: "no", exit_code: 1 }], "live");
    expect(text).toBe("$ [shell] false …\r\nno\r\n[exit 1]\r\nlive");
  });
});
