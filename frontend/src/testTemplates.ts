/**
 * Ready-to-send templates for editor test panels.
 *
 * Deterministic (no LLM, no network): params/query JSON for "Проверка запроса"
 * and a topical phrase for "Выполнить с AI" / agent "Тестовый запуск",
 * derived from the tool/agent definition so any tool works out of the box.
 */

export interface TemplateParam {
  name: string;
  type?: string;
  description?: string;
  required?: boolean;
  enum?: string[] | string | null;
}

export interface ParamSchema {
  properties?: Record<
    string,
    { type?: string; format?: string; description?: string; enum?: unknown[] }
  >;
  required?: string[];
}

export interface ToolLike {
  name: string;
  slug?: string;
  description?: string;
  /** Flat parameter list (editor form) or a JSON schema (`/v1/tools`). */
  parameters?: TemplateParam[] | Record<string, unknown>;
  query?: Record<string, string>;
}

type Translate = (key: string, options?: Record<string, unknown>) => string;

/** Local calendar date as YYYY-MM-DD (not UTC — dates are user-facing). */
export function localIsoDay(offsetDays = 0, base = new Date()): string {
  const day = new Date(base.getFullYear(), base.getMonth(), base.getDate() + offsetDays);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${day.getFullYear()}-${month}-${date}`;
}

/** JSON-schema properties → flat parameter list. */
export function paramsFromSchema(schema: ParamSchema | undefined): TemplateParam[] {
  const required = new Set(schema?.required ?? []);
  return Object.entries(schema?.properties ?? {}).map(([name, prop]) => ({
    name,
    type: prop.format === "date" ? "date" : prop.type,
    description: prop.description ?? "",
    required: required.has(name),
    enum: Array.isArray(prop.enum) ? prop.enum.map(String) : null,
  }));
}

function normalizeParams(
  raw: TemplateParam[] | Record<string, unknown> | undefined,
): TemplateParam[] {
  if (!raw) {
    return [];
  }
  if (Array.isArray(raw)) {
    return raw;
  }
  return paramsFromSchema(raw as ParamSchema);
}

function enumValues(param: TemplateParam): string[] {
  if (Array.isArray(param.enum)) {
    return param.enum.map(String).filter(Boolean);
  }
  return String(param.enum ?? "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
}

function quotedExample(description?: string): string | null {
  const match = /«([^»]{2,60})»/.exec(description ?? "");
  return match ? match[1] : null;
}

/** Example value for one declared parameter. */
export function exampleValue(
  param: TemplateParam,
  range: { start: string; end: string },
): unknown {
  const values = enumValues(param);
  if (values.length) {
    return values[0];
  }
  const name = param.name.toLowerCase();
  const text = `${param.name} ${param.description ?? ""}`.toLowerCase();
  if (param.type === "boolean") {
    return true;
  }
  if (param.type === "integer" || param.type === "number") {
    return /year|год/.test(text) ? 2025 : 1;
  }
  if (param.type === "date" || /yyyy-mm-dd/.test(text)) {
    if (/start|from|с\b|начала/.test(text)) {
      return range.start;
    }
    if (/end|to\b|по\b|оконч/.test(text)) {
      return range.end;
    }
    return range.end;
  }
  const quoted = quotedExample(param.description);
  if (quoted) {
    return quoted;
  }
  if (name === "base") {
    return "USD";
  }
  if (name === "quotes" || name === "symbols") {
    return "EUR";
  }
  if (/currenc|валют/.test(text)) {
    const codes = (param.description ?? "").match(/\b[A-Z]{3}\b/g) ?? [];
    return codes.find((code) => code !== "ISO") ?? "USD";
  }
  if (/cit|город/.test(text)) {
    return "Минск";
  }
  if (name === "q" || /query|search|запрос|текст/.test(text)) {
    return "курс доллара";
  }
  if (/year|год/.test(text)) {
    return 2025;
  }
  return "test";
}

/** Параметры, которые полезны и без `required`: основной вход инструмента. */
const PRIMARY_OPTIONAL = new Set([
  "currency",
  "base",
  "quotes",
  "q",
  "query",
  "search",
  "city",
]);

/** `{"param": value, ...}`: обязательные + основные необязательные (currency/q/city…). */
export function toolParamsTemplate(
  parameters: TemplateParam[],
  range = { start: localIsoDay(-30), end: localIsoDay() },
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const param of parameters) {
    if (!param.name) {
      continue;
    }
    if (!param.required && !PRIMARY_OPTIONAL.has(param.name.toLowerCase())) {
      continue;
    }
    result[param.name] = exampleValue(param, range);
  }
  return result;
}

/**
 * Extra query overrides for placeholders of optional parameters, e.g.
 * `ondate: {date}` → `ondate: 2026-11-21` so the test request is ready to send.
 */
export function toolQueryTemplate(
  query: Record<string, string>,
  parameters: TemplateParam[],
  range = { start: localIsoDay(-30), end: localIsoDay() },
): Record<string, string> {
  const byName = new Map(parameters.map((param) => [param.name, param]));
  const placeholders = new Map<string, TemplateParam>();
  for (const raw of Object.values(query ?? {})) {
    for (const match of String(raw).matchAll(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g)) {
      const param = byName.get(match[1]);
      if (param && !param.required) {
        placeholders.set(param.name, param);
      }
    }
  }
  // Один необязательный плейсхолдер = однозначный готовый запрос; несколько
  // (date/from/to/group) — взаимоисключающие режимы, шаблон не навязываем.
  if (placeholders.size > 1) {
    return {};
  }
  const result: Record<string, string> = {};
  for (const [key, raw] of Object.entries(query ?? {})) {
    for (const match of String(raw).matchAll(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g)) {
      const param = byName.get(match[1]);
      if (!param || param.required) {
        continue;
      }
      result[key] = String(exampleValue(param, range));
    }
  }
  return result;
}

export function queryText(template: Record<string, string>): string {
  return Object.entries(template)
    .map(([key, value]) => `${key}: ${value}`)
    .join("\n");
}

/** Natural-language example request that matches the tool's meaning. */
export function toolPrompt(
  tool: ToolLike,
  t: Translate,
  range = { start: localIsoDay(-30), end: localIsoDay() },
): string {
  const parameters = normalizeParams(tool.parameters);
  const byName = new Map(parameters.map((param) => [param.name, param]));
  const slug = (tool.slug ?? "").toLowerCase();
  const haystack = `${tool.name} ${tool.slug ?? ""} ${tool.description ?? ""}`.toLowerCase();

  const currencyParam = byName.get("currency");
  const currency = currencyParam
    ? String(exampleValue(currencyParam, range))
    : "";
  const dateParam = byName.get("date") ?? byName.get("ondate");
  const date = dateParam ? String(exampleValue(dateParam, range)) : "";
  const hasRange = byName.has("start") && byName.has("end");
  const start = byName.has("start") ? String(exampleValue(byName.get("start")!, range)) : "";
  const end = byName.has("end") ? String(exampleValue(byName.get("end")!, range)) : "";
  const searchParam =
    byName.get("q") ??
    byName.get("query") ??
    parameters.find((param) => /search|запрос/i.test(`${param.name} ${param.description ?? ""}`));
  const cityParam = parameters.find((param) =>
    /cit|город/i.test(`${param.name} ${param.description ?? ""}`),
  );
  const baseParam = byName.get("base");
  const quotesParam = byName.get("quotes") ?? byName.get("symbols");

  if (/server.?time|get_server_time|серверн/.test(`${slug} ${haystack}`)) {
    return t("testTemplates.timeServer");
  }
  if (slug === "calculator" || /calcul|калькул/.test(haystack)) {
    return t("testTemplates.calc");
  }
  if (hasRange && /chart|график|dynamics|динамик/.test(haystack)) {
    return currency
      ? t("testTemplates.chart", { currency, start, end })
      : t("testTemplates.period", { start, end });
  }
  if (baseParam || quotesParam) {
    return t("testTemplates.fxPair", {
      base: baseParam ? String(exampleValue(baseParam, range)) : "EUR",
      quotes: quotesParam ? String(exampleValue(quotesParam, range)) : "USD",
    });
  }
  if (searchParam) {
    return t("testTemplates.search", {
      query: String(exampleValue(searchParam, range)),
    });
  }
  if (cityParam) {
    return t("testTemplates.weather", {
      city: String(exampleValue(cityParam, range)),
    });
  }
  if (currency && /rate|курс/.test(haystack)) {
    return date
      ? t("testTemplates.currencyOn", { currency, date })
      : t("testTemplates.currency", { currency });
  }
  if (/all.*rates|все.*курс|rates.?all/.test(haystack)) {
    return t("testTemplates.ratesAll", { date: date || range.end });
  }
  if (/time|врем/.test(haystack) && slug !== "nbrb_rate") {
    return t("testTemplates.timeZone");
  }
  const args = Object.entries(toolParamsTemplate(parameters, range))
    .map(([key, value]) => `${key}=${String(value)}`)
    .join(", ");
  if (!args) {
    return tool.name.trim()
      ? t("testTemplates.genericToolNoArgs", { name: tool.name.trim() })
      : t("testTemplates.toolEmpty");
  }
  return t("testTemplates.genericTool", {
    name: tool.name.trim() || tool.slug || "",
    args,
  });
}

/** Example test-run message for an agent, picked from its first selected tool. */
export function agentTestPrompt(
  selectedTools: string[],
  specs: ToolLike[],
  t: Translate,
): string {
  const byName = new Map(specs.map((spec) => [spec.name, spec]));
  for (const name of selectedTools) {
    const spec = byName.get(name);
    if (spec) {
      return toolPrompt(spec, t);
    }
  }
  return t("testTemplates.genericAgent");
}
