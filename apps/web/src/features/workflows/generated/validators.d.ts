export interface AjvError { instancePath: string; message?: string; params?: Record<string, unknown> }
export interface Validator { (data: unknown): boolean; errors?: AjvError[] | null }
export const start: Validator;
export const end: Validator;
export const agent: Validator;
export const team: Validator;
export const tool: Validator;
export const http_request: Validator;
export const condition: Validator;
export const parallel: Validator;
export const merge: Validator;
export const human_approval: Validator;
export const subworkflow: Validator;
export const python: Validator;
export const shell: Validator;
export const knowledge: Validator;
export const memory: Validator;
