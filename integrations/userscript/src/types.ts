export type Support = "supported" | "partial" | "unsupported" | "not_verified";

export interface Rule {
  selectors?: string[];
  phrases?: string[];
}

export interface Adapter {
  id: string;
  name: string;
  schema_version: 1;
  enabled: boolean;
  real_provider: boolean;
  origins: string[];
  selectors: {
    input: string;
    send: string;
    reply_container: string;
    stop?: string;
    reply_exclude?: string;
    user_message?: string;
    generating?: string;
    keep_working?: string;
    create_pr?: string;
    pr_ready?: string;
    pr_link?: string;
    repo_selector?: string;
    new_session?: string;
    tool_call_limit?: string;
    feedback_close?: string;
    agent_marker?: string;
  };
  stop_rules: Rule;
  error_rules?: { session_expired?: Rule; rate_limited?: Rule; provider_error?: Rule };
  completion: {
    stable_ms: number;
    timeout_ms: number;
    start_timeout_ms?: number;
    idle_ms?: number;
    tool_limit_settle_ms?: number;
  };
  capabilities: Record<string, Support | number>;
}

export type CommandName =
  | "new_session"
  | "submit"
  | "keep_working"
  | "stop"
  | "read_last_reply"
  | "selector_test"
  | "select_repo"
  | "create_pr"
  | "close_feedback";

export type AgentState =
  | "ready"
  | "generating"
  | "idle"
  | "keep_working_visible"
  | "tool_call_limit"
  | "pr_ready"
  | "needs_human"
  | "offline";

export type Condition = "ok" | "waiting_for_user" | "rate_limited" | "session_expired" | "provider_error";

export type InboundMessage =
  | { type: "pairing_required"; reason?: string }
  | { type: "pair_failed"; reason: "no_active_code" | "bad_code" }
  | { type: "paired"; device_id: string; credential: string }
  | {
      type: "welcome";
      protocol_version: 1;
      bridge_version: string;
      tab_id: string;
      session_token: string;
      session_expires_in_ms: number;
      heartbeat_interval_ms: number;
      adapter: Adapter;
      paused: boolean;
    }
  | { type: "heartbeat_ack"; session_token: string; session_expires_in_ms: number }
  | { type: "adapter"; adapter: Adapter }
  | { type: "prompt"; request_id: string; idempotency_key: string; text: string; timeout_ms: number }
  | {
      type: "command";
      request_id: string;
      name: CommandName;
      args: { text?: string; repo?: string; highlight?: boolean };
      timeout_ms: number;
    }
  | { type: "resumed" }
  | { type: "attention" }
  | { type: "rotate"; device_id: string; credential: string };

export interface ResultError {
  code: string;
  message: string;
}

export type OutboundMessage =
  | {
      type: "hello";
      script_version: string;
      page_origin: string;
      page_url: string;
      page_title: string;
      tab_key: string;
      device_id?: string;
      credential?: string;
      inflight_request_id?: string;
      resuming?: boolean;
    }
  | { type: "pair"; code: string; device_name: string }
  | { type: "heartbeat"; session_token: string }
  | {
      type: "state";
      condition: Condition;
      reason?: string | null;
      agent_state?: AgentState | null;
      page_url?: string;
      page_title?: string;
    }
  | { type: "delta"; request_id: string; offset: number; text: string }
  | {
      type: "result";
      request_id: string;
      ok: boolean;
      content?: string;
      data?: Record<string, unknown>;
      error?: ResultError;
    }
  | { type: "event"; kind: string; detail?: string | null };

export type Send = (msg: OutboundMessage) => void;
