import type { Tool, ToolMethod, ToolParamType, TransformConfig } from "../../types";

export type NumberField = number | string;

export interface ParamDraft {
  name: string;
  type: ToolParamType;
  description: string;
  required: boolean;
  enum: string;
}

export interface ToolFormState {
  slug: string;
  name: string;
  description: string;
  method: ToolMethod;
  headers: string;
  url: string;
  query: string;
  body_template: string;
  content_type: string;
  timeout_seconds: NumberField;
  /** inherit — системный лимит, max — не обрезать, custom — своё число. */
  output_mode: "inherit" | "max" | "custom";
  output_chars: NumberField;
  transform: TransformConfig;
  enabled: boolean;
  parameters: ParamDraft[];
}

export const METHOD_OPTIONS: { value: ToolMethod; label: string }[] = [
  { value: "GET", label: "GET" },
  { value: "POST", label: "POST" },
  { value: "PUT", label: "PUT" },
  { value: "PATCH", label: "PATCH" },
  { value: "DELETE", label: "DELETE" },
];

export const PARAM_TYPE_OPTIONS: { value: ToolParamType; label: string }[] = [
  { value: "string", label: "string" },
  { value: "number", label: "number" },
  { value: "integer", label: "integer" },
  { value: "boolean", label: "boolean" },
  { value: "date", label: "date" },
];

export const CONTENT_TYPES = [
  "application/json",
  "application/x-www-form-urlencoded",
  "text/plain",
];

export const EMPTY_TOOL_FORM: ToolFormState = {
  slug: "",
  name: "",
  description: "",
  method: "GET",
  url: "",
  headers: "",
  query: "",
  body_template: "",
  content_type: "application/json",
  timeout_seconds: 20,
  output_mode: "inherit",
  output_chars: 20000,
  transform: emptyTransform(),
  enabled: true,
  parameters: [],
};

export function emptyTransform(): TransformConfig {
  return {
    mode: "raw",
    format: "tsv",
    levels: [],
    max_rows: 2000,
    max_chars: 40000,
    dictionary: true,
    filter_columns: [],
    agg_group_by: [],
    agg_metrics: [],
    cache_ttl_seconds: 300,
    rag: { enabled: false, group_by: [], top_k: 8, max_chunks: 5000 },
  };
}

export function parseCommaList(text: string): string[] {
  return text
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
}

export function parseKeyValueLines(text: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed) {
      continue;
    }
    const index = trimmed.indexOf(":");
    if (index <= 0) {
      continue;
    }
    const key = trimmed.slice(0, index).trim();
    if (key) {
      result[key] = trimmed.slice(index + 1).trim();
    }
  }
  return result;
}

export function parseEnumText(text: string): string[] | null {
  const values = text
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  return values.length ? values : null;
}

export function formFromTool(tool: Tool): ToolFormState {
  return {
    slug: tool.slug,
    name: tool.name,
    description: tool.description ?? "",
    method: tool.method,
    url: tool.url,
    // Secrets not returned by API — leave blank to keep stored headers on PATCH.
    headers: "",
    query: Object.entries(tool.query ?? {})
      .map(([key, value]) => `${key}: ${value}`)
      .join("\n"),
    body_template: tool.body_template ?? "",
    content_type: tool.content_type || "application/json",
    timeout_seconds: tool.timeout_seconds ?? 20,
    transform: tool.transform
      ? (JSON.parse(JSON.stringify(tool.transform)) as TransformConfig)
      : emptyTransform(),
    output_mode:
      tool.max_output_chars === -1
        ? "max"
        : tool.max_output_chars
          ? "custom"
          : "inherit",
    output_chars: tool.max_output_chars && tool.max_output_chars > 0
      ? tool.max_output_chars
      : 20000,
    enabled: tool.enabled,
    parameters: (tool.parameters ?? []).map((param) => ({
      name: param.name,
      type: param.type,
      description: param.description ?? "",
      required: param.required,
      enum: (param.enum ?? []).join(", "),
    })),
  };
}

export function paramsCount(schema: Record<string, unknown> | undefined): number {
  const properties = (schema as { properties?: Record<string, unknown> } | undefined)?.properties;
  return properties ? Object.keys(properties).length : 0;
}
