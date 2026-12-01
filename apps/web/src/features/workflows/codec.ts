import { parse, stringify } from "yaml";
import { type Definition, DefinitionSchema } from "./model";

export type Format = "json" | "yaml";

export const toText = (d: Definition, format: Format): string => (format === "json" ? JSON.stringify(d, null, 2) : stringify(d));

/** YAML is a superset of JSON, so one parser reads both. Throws when the text is not a definition. */
export const fromText = (text: string): Definition => DefinitionSchema.parse(parse(text));
