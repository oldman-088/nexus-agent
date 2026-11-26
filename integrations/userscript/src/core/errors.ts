export type ErrorCode =
  | "SELECTOR_NOT_FOUND"
  | "SEND_FAILED"
  | "GENERATION_TIMEOUT"
  | "SESSION_EXPIRED"
  | "RATE_LIMITED"
  | "USER_ACTION_REQUIRED"
  | "TOOL_CALL_LIMIT"
  | "UNCERTAIN_SUBMISSION"
  | "PROVIDER_ERROR"
  | "COMMAND_FAILED"
  | "CANCELLED";

/** A typed failure reported to the bridge. Messages never contain prompt or reply text. */
export class NexusError extends Error {
  readonly code: ErrorCode;

  constructor(code: ErrorCode, message: string) {
    super(message);
    this.name = "NexusError";
    this.code = code;
  }
}

export function toResultError(err: unknown): { code: ErrorCode; message: string } {
  if (err instanceof NexusError) return { code: err.code, message: err.message.slice(0, 300) };
  return { code: "COMMAND_FAILED", message: "Unexpected error in the userscript." };
}
