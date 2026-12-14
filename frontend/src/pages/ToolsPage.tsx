import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Code,
  Collapse,
  Group,
  Loader,
  Modal,
  NumberInput,
  ScrollArea,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { apiFetch, asItems, errorMessage, jsonBody } from "../api";
import {
  IconAction,
  PageHeader,
  readViewMode,
  saveViewMode,
  ViewToggle,
  type ViewMode,
} from "../components/PageHeader";
import { Markdown } from "../components/Markdown";
import { PlusIcon, UploadIcon } from "../components/icons";
import { EntityExportModal } from "../components/EntityExportModal";
import { EntityImportModal } from "../components/EntityImportModal";
import { downloadJson } from "../download";
import { FIELD_ORDER, NO_AUTOFILL } from "../formAttrs";
import { useAssistForm } from "../assist";
import { notifySuccess } from "../notify";
import {
  PublishSwitch,
  ScopeControl,
  SortDirectionButton,
  SortSelect,
  SortableTh,
  StatusBadge,
  StatusFilter,
  type CatalogOrder,
  type CatalogSort,
} from "../components/catalogUi";
import { formatDate } from "../format";
import { PageBreadcrumbs } from "../components/PageBreadcrumbs";
import { roleOf, useSession } from "../components/AppLayout";
import type {
  Tool,
  ToolAiCall,
  ToolAiTestResult,
  ToolDeleteResult,
  ToolList,
  ToolMethod,
  ToolParamType,
  ToolPatch,
  ToolSpec,
  ToolSuggestion,
  ToolTestResult,
  ToolUpsert,
  ToolUsage,
  ToolBundle,
  EntityImportResult,
} from "../types";
import { TransformEditor } from "./tools/TransformEditor";
import {
  CONTENT_TYPES,
  EMPTY_TOOL_FORM,
  METHOD_OPTIONS,
  PARAM_TYPE_OPTIONS,
  formFromTool,
  paramsCount,
  parseEnumText,
  parseKeyValueLines,
  type ParamDraft,
  type ToolFormState,
} from "./tools/toolFormUtils";
import { useBaselineDirty, useUnsavedGuard } from "../unsavedChanges";
import { matchesPageSearch } from "../pageSearch";
import {
  localIsoDay,
  queryText,
  toolParamsTemplate,
  toolPrompt,
  toolQueryTemplate,
} from "../testTemplates";

type CustomToolCardProps = {
  tool: Tool;
  canEdit: boolean;
  onOpen: (tool: Tool) => void;
  onEdit: (tool: Tool) => void;
  onPublish: (tool: Tool) => void;
  onClone: (tool: Tool) => void;
  onDelete: (tool: Tool) => void;
  onExport: (tool: Tool) => void;
};

/** Компактная плашка: URL спрятан в Collapse, без горизонтального скролла. */
function CustomToolCard({
  tool,
  canEdit,
  onOpen,
  onEdit,
  onPublish,
  onClone,
  onDelete,
  onExport,
}: CustomToolCardProps) {
  const { t } = useTranslation();
  const [detailsOpen, setDetailsOpen] = useState(false);

  return (
    <Card
      withBorder
      style={{ overflow: "hidden", minWidth: 0, cursor: "pointer" }}
      onClick={() => onOpen(tool)}
    >
      <Stack gap="xs">
        <Group justify="space-between" gap="xs" wrap="nowrap">
          <Text fw={600} lineClamp={1} style={{ minWidth: 0 }} title={tool.name}>
            {tool.name}
          </Text>
          <Group gap={4} wrap="nowrap" style={{ flexShrink: 0 }}>
            {tool.enabled ? null : (
              <Badge variant="light" color="orange">
                {t("tools.disabledLong")}
              </Badge>
            )}
            {canEdit ? (
              <PublishSwitch
                published={tool.status === "published"}
                onChange={() => onPublish(tool)}
              />
            ) : (
              <StatusBadge status={tool.status} />
            )}
          </Group>
        </Group>
        <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
          <Badge variant="outline" style={{ flexShrink: 0 }}>
            {tool.method}
          </Badge>
          <Text size="xs" c="dimmed" ff="monospace" truncate title={tool.slug}>
            {tool.slug}
          </Text>
        </Group>
        {tool.description ? (
          <Text size="sm" c="dimmed" lineClamp={2}>
            {tool.description}
          </Text>
        ) : null}
        <UnstyledButton
          onClick={() => setDetailsOpen((open) => !open)}
          aria-expanded={detailsOpen}
        >
          <Text size="xs" c="blue.5">
            {detailsOpen ? t("tools.hideDetails") : t("tools.showDetails")}
          </Text>
        </UnstyledButton>
        <Collapse expanded={detailsOpen}>
          <Code
            block
            title={tool.url}
            style={{
              fontSize: 11,
              whiteSpace: "pre-wrap",
              overflowWrap: "anywhere",
              wordBreak: "break-word",
              maxWidth: "100%",
            }}
          >
            {tool.url}
          </Code>
        </Collapse>
        <Text size="xs" c="dimmed">
          {formatDate(tool.updated_at)}
        </Text>
        <Group
          gap={6}
          justify="flex-end"
          mt="auto"
          onClick={(event) => event.stopPropagation()}
          onMouseDown={(event) => event.stopPropagation()}
        >
          <IconAction kind="export" label={t("common.export")} onClick={() => onExport(tool)} />
          {canEdit ? (
            <IconAction kind="copy" label={t("common.clone")} onClick={() => onClone(tool)} />
          ) : null}
          {canEdit ? (
            <IconAction kind="edit" label={t("common.edit")} onClick={() => onEdit(tool)} />
          ) : null}
          {canEdit ? (
            <IconAction kind="delete" label={t("common.delete")} onClick={() => onDelete(tool)} />
          ) : null}
        </Group>
      </Stack>
    </Card>
  );
}

/** Инструменты: встроенные и свои HTTP-инструменты (без кода). */
export function ToolsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const { slug: routeSlug } = useParams<{ slug: string }>();
  const isNewRoute = location.pathname === "/tools/new";
  const editorRoute = Boolean(routeSlug) || isNewRoute;
  const me = useSession();
  const isSuperadmin = me.user.is_superadmin;
  const canWrite = roleOf(me) !== "user";
  const scopeOptions: { label: string; value: "mine" | "shared" | "all" }[] = [
    ...(isSuperadmin ? [{ label: t("agents.scopes.all"), value: "all" as const }] : []),
    { label: t("agents.scopes.shared"), value: "shared" },
    ...(canWrite ? [{ label: t("agents.scopes.owned"), value: "mine" as const }] : []),
  ];
  const [scope, setScope] = useState<"mine" | "shared" | "all">(
    isSuperadmin ? "all" : canWrite ? "mine" : "shared",
  );
  const [view, setView] = useState<ViewMode>(() => readViewMode("tools"));

  const [builtinTools, setBuiltinTools] = useState<ToolSpec[]>([]);
  const [customTools, setCustomTools] = useState<Tool[]>([]);
  const [pageSearch, setPageSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [publishingSlug, setPublishingSlug] = useState<string | null>(null);
  const [cloningSlug, setCloningSlug] = useState<string | null>(null);
  const [sort, setSort] = useState<CatalogSort>("name");
  const [order, setOrder] = useState<CatalogOrder>("asc");
  const [statusFilter, setStatusFilter] = useState<"all" | "published" | "draft">("all");
  const [schemaTool, setSchemaTool] = useState<ToolSpec | null>(null);
  const [exportTarget, setExportTarget] = useState<Tool | null>(null);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  // Конструктор инструмента
  const [builderOpen, setBuilderOpen] = useState(false);
  const [editingTool, setEditingTool] = useState<Tool | null>(null);
  const [form, setForm] = useState<ToolFormState>(EMPTY_TOOL_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [assistText, setAssistText] = useState("");
  const [assistBusy, setAssistBusy] = useState(false);
  const [assistHints, setAssistHints] = useState<string[]>([]);
  const builderDraft = useMemo(
    () => ({ form, assistText }),
    [form, assistText],
  );
  const { dirty: builderDirty, captureBaseline: captureBuilder } = useBaselineDirty(
    builderDraft,
    builderOpen,
  );

  const openBuilder = useCallback(() => {
    setBuilderOpen(true);
  }, []);

  const filteredCustomTools = useMemo(
    () =>
      customTools.filter((tool) =>
        matchesPageSearch(pageSearch, [
          tool.name,
          tool.slug,
          tool.description,
          tool.method,
          tool.url,
        ]),
      ),
    [customTools, pageSearch],
  );

  const filteredBuiltinTools = useMemo(
    () =>
      builtinTools.filter((tool) =>
        matchesPageSearch(pageSearch, [tool.name, tool.description, tool.source]),
      ),
    [builtinTools, pageSearch],
  );

  useAssistForm(
    "tool",
    builderOpen
      ? {
          page_search: pageSearch,
          slug: form.slug,
          name: form.name,
          description: form.description,
          method: form.method,
          url: form.url,
          headers: form.headers,
          query: form.query,
          body_template: form.body_template,
          content_type: form.content_type,
          timeout_seconds: form.timeout_seconds,
          parameters: form.parameters,
        }
      : { page_search: pageSearch },
    (fields) => {
      const next: Partial<ToolFormState> = {};
      const stringKeys: (keyof ToolFormState)[] = [
        "slug",
        "name",
        "description",
        "url",
        "body_template",
        "content_type",
      ];
      for (const key of stringKeys) {
        const value = fields[key as string];
        if (typeof value === "string" && value.trim()) {
          (next[key] as unknown) = value;
        }
      }
      if (
        typeof fields.method === "string" &&
        ["GET", "POST", "PUT", "PATCH", "DELETE"].includes(fields.method)
      ) {
        next.method = fields.method as ToolMethod;
      }
      const mapToLines = (value: unknown): string | null => {
        if (!value || typeof value !== "object" || Array.isArray(value)) {
          return null;
        }
        return Object.entries(value as Record<string, unknown>)
          .map(([key, item]) => `${key}: ${String(item)}`)
          .join("\n");
      };
      const headers = mapToLines(fields.headers);
      if (headers !== null) {
        next.headers = headers;
      }
      const query = mapToLines(fields.query);
      if (query !== null) {
        next.query = query;
      }
      const timeout = Number(fields.timeout_seconds);
      if (Number.isFinite(timeout) && timeout >= 1) {
        next.timeout_seconds = Math.min(60, Math.round(timeout));
      }
      if (Array.isArray(fields.parameters)) {
        const drafts: ParamDraft[] = [];
        for (const item of fields.parameters) {
          if (!item || typeof item !== "object") {
            continue;
          }
          const param = item as Record<string, unknown>;
          const name = String(param.name ?? "").trim();
          if (!/^[a-zA-Z_][a-zA-Z0-9_]{0,40}$/.test(name)) {
            continue;
          }
          const type = ["string", "number", "integer", "boolean"].includes(String(param.type))
            ? (param.type as ToolParamType)
            : "string";
          drafts.push({
            name,
            type,
            description: String(param.description ?? ""),
            required: param.required !== false,
            enum: Array.isArray(param.enum) ? param.enum.map(String).join(", ") : "",
          });
        }
        if (drafts.length) {
          next.parameters = drafts;
        }
      }
      if (Object.keys(next).length === 0) {
        return t("tools.noFieldsFromModel");
      }
      if (!builderOpen) {
        captureBuilder({
          form: editingTool ? formFromTool(editingTool) : EMPTY_TOOL_FORM,
          assistText: "",
        });
      }
      setForm((prev) => ({ ...prev, ...next }));
      openBuilder();
      return null;
    },
    (query) => {
      setPageSearch(query);
      return null;
    },
  );

  // Проверка в редакторе инструмента (текущая, возможно несохранённая форма).
  const [testParams, setTestParams] = useState("{}");
  const [testQuery, setTestQuery] = useState("");
  const [testBusy, setTestBusy] = useState(false);
  const [testError, setTestError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<ToolTestResult | null>(null);
  const [aiPrompt, setAiPrompt] = useState("");
  const [aiBusy, setAiBusy] = useState(false);
  const [aiPicked, setAiPicked] = useState<Record<string, unknown> | null>(null);
  const [aiAnswer, setAiAnswer] = useState<{ answer: string | null; error: string | null } | null>(
    null,
  );
  const [aiCalls, setAiCalls] = useState<ToolAiCall[]>([]);
  const [aiLogsOpen, setAiLogsOpen] = useState(false);
  // Шаблоны теста обновляются из формы, пока пользователь не правил поле вручную.
  const [paramsTouched, setParamsTouched] = useState(false);
  const [queryTouched, setQueryTouched] = useState(false);
  const [promptTouched, setPromptTouched] = useState(false);

  // Удаление
  const [deleteTarget, setDeleteTarget] = useState<Tool | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteUsage, setDeleteUsage] = useState<ToolUsage | null>(null);

  const loadTools = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [builtinData, customData] = await Promise.all([
        apiFetch<ToolSpec[]>("/v1/tools"),
        apiFetch<ToolList>(
          `/v1/tools/custom?include_disabled=true&scope=${scope}&sort=${sort}&order=${order}&status=${statusFilter}`,
        ),
      ]);
      setBuiltinTools(asItems(builtinData).filter((tool) => tool.source === "builtin"));
      setCustomTools(asItems(customData));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [scope, sort, order, statusFilter]);

  useEffect(() => {
    void loadTools();
  }, [loadTools]);

  const changeView = (value: ViewMode) => {
    setView(value);
    saveViewMode("tools", value);
  };

  const setField = <K extends keyof ToolFormState>(key: K, value: ToolFormState[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const buildTestTemplates = useCallback(
    (state: ToolFormState) => {
      const range = { start: localIsoDay(-30), end: localIsoDay() };
      const parameters = state.parameters
        .filter((param) => param.name.trim())
        .map((param) => ({
          name: param.name.trim(),
          type: param.type,
          description: param.description,
          required: param.required,
          enum: param.enum,
        }));
      const queryMap = parseKeyValueLines(state.query);
      return {
        params: toolParamsTemplate(parameters, range),
        query: toolQueryTemplate(queryMap, parameters, range),
        prompt: toolPrompt(
          {
            name: state.name,
            slug: state.slug,
            description: state.description,
            parameters,
            query: queryMap,
          },
          t,
          range,
        ),
      };
    },
    [t],
  );

  // Готовые к отправке шаблоны теста: параметры, query и фраза для «Выполнить с AI».
  useEffect(() => {
    if (!builderOpen) {
      return;
    }
    const template = buildTestTemplates(form);
    if (!paramsTouched) {
      setTestParams(JSON.stringify(template.params, null, 2));
    }
    if (!queryTouched) {
      setTestQuery(queryText(template.query));
    }
    if (!promptTouched) {
      setAiPrompt(template.prompt);
    }
  }, [
    builderOpen,
    form,
    paramsTouched,
    queryTouched,
    promptTouched,
    buildTestTemplates,
  ]);

  const resetTestTemplates = () => {
    setParamsTouched(false);
    setQueryTouched(false);
    setPromptTouched(false);
  };

  const openCreate = () => {
    setEditingTool(null);
    resetTestTemplates();
    const next = { form: EMPTY_TOOL_FORM, assistText: "" };
    setForm(next.form);
    setAssistText(next.assistText);
    setAssistHints([]);
    setFormError(null);
    captureBuilder(next);
    setBuilderOpen(true);
  };

  const openEdit = (tool: Tool) => {
    setEditingTool(tool);
    resetTestTemplates();
    const next = { form: formFromTool(tool), assistText: "" };
    setForm(next.form);
    setAssistText(next.assistText);
    setAssistHints([]);
    setFormError(null);
    // Последний успешный тест пользователя важнее авто-шаблона.
    const last = tool.last_test;
    if (last) {
      setParamsTouched(true);
      setQueryTouched(true);
      setTestParams(JSON.stringify(last.params ?? {}, null, 2));
      setTestQuery(
        Object.entries(last.query ?? {})
          .map(([key, value]) => `${key}: ${value}`)
          .join("\n"),
      );
      if (last.prompt) {
        setPromptTouched(true);
        setAiPrompt(last.prompt);
      }
    }
    captureBuilder(next);
    setBuilderOpen(true);
  };

  const closeBuilder = () => {
    setBuilderOpen(false);
    setEditingTool(null);
    if (editorRoute) {
      navigate("/tools");
    }
  };

  const openEditRoute = (tool: Tool) => navigate(`/tools/${encodeURIComponent(tool.slug)}`);

  useEffect(() => {
    if (!editorRoute && builderOpen) {
      setBuilderOpen(false);
      setEditingTool(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editorRoute]);

  useEffect(() => {
    if (routeSlug) {
      apiFetch<Tool>(`/v1/tools/${encodeURIComponent(routeSlug)}`)
        .then((tool) => openEdit(tool))
        .catch((err) => setError(errorMessage(err)));
    } else if (isNewRoute) {
      openCreate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeSlug, isNewRoute]);

  const addDateRange = () => {
    setForm((prev) => {
      const existing = new Set(prev.parameters.map((param) => param.name));
      const next = [...prev.parameters];
      if (!existing.has("date_from")) {
        next.push({
          name: "date_from",
          type: "date",
          description: t("tools.dateFromHint"),
          required: false,
          enum: "",
        });
      }
      if (!existing.has("date_to")) {
        next.push({
          name: "date_to",
          type: "date",
          description: t("tools.dateToHint"),
          required: false,
          enum: "",
        });
      }
      return { ...prev, parameters: next };
    });
  };

  const addParam = () => {
    setForm((prev) => ({
      ...prev,
      parameters: [
        ...prev.parameters,
        { name: "", type: "string", description: "", required: true, enum: "" },
      ],
    }));
  };

  const updateParam = <K extends keyof ParamDraft>(index: number, key: K, value: ParamDraft[K]) => {
    setForm((prev) => ({
      ...prev,
      parameters: prev.parameters.map((param, idx) =>
        idx === index ? { ...param, [key]: value } : param,
      ),
    }));
  };

  const removeParam = (index: number) => {
    setForm((prev) => ({
      ...prev,
      parameters: prev.parameters.filter((_param, idx) => idx !== index),
    }));
  };

  const handleAssistTool = async () => {
    const description = assistText.trim();
    if (description.length < 3) {
      setFormError(t("tools.describeRequired"));
      return;
    }
    setAssistBusy(true);
    setFormError(null);
    setAssistHints([]);
    try {
      const result = await apiFetch<ToolSuggestion>("/v1/assist/tool", {
        method: "POST",
        body: jsonBody({ description }),
      });
      setForm((prev) => ({
        ...prev,
        slug: prev.slug || result.slug,
        name: result.name || prev.name,
        description: result.description || prev.description,
        method: result.method,
        url: result.url || prev.url,
        headers: Object.keys(result.headers).length
          ? Object.entries(result.headers)
              .map(([key, value]) => `${key}: ${value}`)
              .join("\n")
          : prev.headers,
        query: Object.keys(result.query).length
          ? Object.entries(result.query)
              .map(([key, value]) => `${key}: ${value}`)
              .join("\n")
          : prev.query,
        body_template: result.body_template ?? prev.body_template,
        content_type: result.content_type || prev.content_type,
        parameters: result.parameters.length
          ? result.parameters.map((param) => ({
              name: param.name,
              type: param.type,
              description: param.description,
              required: param.required,
              enum: (param.enum ?? []).join(", "),
            }))
          : prev.parameters,
      }));
      setAssistHints([...(result.notes ? [result.notes] : []), ...result.warnings]);
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setAssistBusy(false);
    }
  };

  const buildToolPayload = (): ToolUpsert => {
    const slug = form.slug.trim();
    const name = form.name.trim();
    const url = form.url.trim();
    if (!name) {
      throw new Error(t("tools.nameRequired"));
    }
    if (!slug) {
      throw new Error(t("tools.slugRequired"));
    }
    if (!url) {
      throw new Error(t("tools.urlRequired"));
    }
    if (form.parameters.some((param) => !param.name.trim())) {
      throw new Error(t("tools.paramNameRequired"));
    }
    return {
      slug,
      name,
      description: form.description.trim(),
      method: form.method,
      url,
      headers: parseKeyValueLines(form.headers),
      query: parseKeyValueLines(form.query),
      body_template: form.body_template.trim() ? form.body_template : null,
      content_type: form.content_type.trim() || "application/json",
      parameters: form.parameters.map((param) => ({
        name: param.name.trim(),
        type: param.type,
        description: param.description.trim(),
        required: param.required,
        enum: parseEnumText(param.enum),
      })),
      timeout_seconds: Number(form.timeout_seconds) || 20,
      transform: form.transform,
      max_output_chars:
        form.output_mode === "max"
          ? -1
          : form.output_mode === "custom"
            ? Math.max(1000, Math.min(2_000_000, Number(form.output_chars) || 20000))
            : null,
      enabled: form.enabled,
    };
  };

  const persistTool = async () => {
    const payload = buildToolPayload();
    const name = payload.name;

    if (editingTool) {
      const { slug, headers, ...rest } = payload;
      const patch: ToolPatch = { ...rest };
      // Slug is immutable except for a superadmin; warn about agent references.
      if (isSuperadmin && slug !== editingTool.slug) {
        patch.slug = slug;
      }
      // Empty headers textarea = keep existing secrets; non-empty replaces the map.
      if (form.headers.trim()) {
        patch.headers = headers;
      }
      await apiFetch<Tool>(`/v1/tools/${encodeURIComponent(editingTool.slug)}`, {
        method: "PATCH",
        body: jsonBody(patch),
      });
      notifySuccess(t("tools.saved", { name }));
    } else {
      await apiFetch<Tool>("/v1/tools", { method: "POST", body: jsonBody(payload) });
      notifySuccess(t("tools.created", { name }));
    }
    captureBuilder({ form, assistText });
    allowBuilderNavigation();
    closeBuilder();
    await loadTools();
  };

  const handleSaveTool = async () => {
    setSaving(true);
    setFormError(null);
    try {
      await persistTool();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const {
    requestLeave: requestBuilderLeave,
    allowNextNavigation: allowBuilderNavigation,
  } = useUnsavedGuard(
    "tool-builder",
    builderOpen && builderDirty,
    async () => {
      setFormError(null);
      try {
        await persistTool();
      } catch (err) {
        setFormError(errorMessage(err));
        throw err;
      }
    },
  );

  /** JSON-объект либо простые пары `K: V` / `K=V` (по строке, `;`, `&`). */
  const parseLooseObject = (text: string): Record<string, unknown> => {
    const raw = text.trim();
    if (!raw) {
      return {};
    }
    if (raw.startsWith("{")) {
      const parsed: unknown = JSON.parse(raw);
      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error(t("tools.testExpectObject"));
      }
      return parsed as Record<string, unknown>;
    }
    const result: Record<string, unknown> = {};
    for (const chunk of raw.split(/[\n;&]+/)) {
      const line = chunk.trim();
      if (!line) {
        continue;
      }
      const match = line.match(/^([^:=]+?)\s*[:=]\s*(.*)$/);
      if (!match) {
        throw new Error(t("tools.testInvalidPair", { pair: line }));
      }
      const key = match[1].trim();
      if (!key) {
        throw new Error(t("tools.testInvalidPair", { pair: line }));
      }
      result[key] = match[2].trim();
    }
    return result;
  };

  const parseTestInputs = (): { params: Record<string, unknown>; query: Record<string, string> } => {
    try {
      const params = parseLooseObject(testParams);
      const query = Object.fromEntries(
        Object.entries(parseLooseObject(testQuery)).map(([key, value]) => [
          key,
          String(value ?? ""),
        ]),
      );
      return { params, query };
    } catch (err) {
      throw new Error(
        err instanceof SyntaxError ? t("tools.testInvalidJson") : errorMessage(err),
      );
    }
  };

  const runTest = async () => {
    setTestBusy(true);
    setTestError(null);
    setTestResult(null);
    setAiPicked(null);
    setAiAnswer(null);
    setAiCalls([]);
    try {
      const { params, query } = parseTestInputs();
      const definition = buildToolPayload();
      setTestResult(
        await apiFetch<ToolTestResult>("/v1/tools/test-draft", {
          method: "POST",
          body: jsonBody({
            definition,
            ref: editingTool?.slug ?? null,
            params,
            query,
          }),
        }),
      );
    } catch (err) {
      setTestError(errorMessage(err));
    } finally {
      setTestBusy(false);
    }
  };

  const runAiTest = async () => {
    const message = aiPrompt.trim();
    if (!message) {
      return;
    }
    setAiBusy(true);
    setTestError(null);
    setTestResult(null);
    setAiPicked(null);
    setAiAnswer(null);
    setAiCalls([]);
    try {
      const definition = buildToolPayload();
      const result = await apiFetch<ToolAiTestResult>("/v1/tools/test-ai", {
        method: "POST",
        body: jsonBody({
          message,
          definition,
          ref: editingTool?.slug ?? null,
        }),
      });
      setTestResult(result);
      setAiPicked({ params: result.params, query: result.query, view: result.view });
      setAiAnswer({ answer: result.answer, error: result.answer_error });
      setAiCalls(result.llm_calls);
      setParamsTouched(true);
      setQueryTouched(true);
      setTestParams(JSON.stringify(result.params, null, 2));
      setTestQuery(
        Object.entries(result.query)
          .map(([key, value]) => `${key}: ${value}`)
          .join("\n"),
      );
    } catch (err) {
      setTestError(errorMessage(err));
    } finally {
      setAiBusy(false);
    }
  };

  const askDeleteTool = (tool: Tool) => {
    setDeleteError(null);
    setDeleteUsage(null);
    setDeleteTarget(tool);
    void apiFetch<ToolUsage>(`/v1/tools/${encodeURIComponent(tool.slug)}/usage`)
      .then((usage) => setDeleteUsage(usage))
      .catch(() => setDeleteUsage(null));
  };

  const onSort = (field: CatalogSort) => {
    if (sort === field) {
      setOrder(order === "asc" ? "desc" : "asc");
    } else {
      setSort(field);
      setOrder("asc");
    }
  };

  const canEditTool = (tool: Tool) =>
    isSuperadmin || (tool.owner?.kind === "user" && tool.owner.id === me.user.id);

  const runExport = async (includeSecrets: boolean) => {
    if (!exportTarget) return;
    setExportBusy(true);
    setExportError(null);
    try {
      const query = includeSecrets ? "?include_secrets=true" : "";
      const bundle = await apiFetch<ToolBundle>(
        `/v1/tools/${encodeURIComponent(exportTarget.slug)}/export${query}`,
      );
      downloadJson(`${exportTarget.slug}.tool.json`, bundle);
      setExportTarget(null);
    } catch (err) {
      setExportError(errorMessage(err));
    } finally {
      setExportBusy(false);
    }
  };

  const importTool = async (data: unknown) => {
    setImportBusy(true);
    setImportError(null);
    try {
      await apiFetch<EntityImportResult>("/v1/tools/import", {
        method: "POST",
        body: jsonBody(data),
      });
      notifySuccess(t("common.importDone"));
      setImportOpen(false);
      await loadTools();
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setImportBusy(false);
    }
  };

  const handleToggleToolPublished = async (tool: Tool) => {
    const publish = tool.status !== "published";
    setPublishingSlug(tool.slug);
    try {
      await apiFetch<Tool>(
        `/v1/tools/${encodeURIComponent(tool.slug)}/${publish ? "publish" : "unpublish"}`,
        { method: "POST" },
      );
      notifySuccess(
        publish
          ? t("tools.published", { name: tool.name })
          : t("tools.unpublished", { name: tool.name }),
      );
      await loadTools();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPublishingSlug(null);
    }
  };

  const handleCloneTool = async (tool: Tool) => {
    const suggested = `${tool.slug}-copy`.slice(0, 64);
    const answer = window.prompt(
      t("tools.cloneSlugPrompt", { slug: tool.slug }),
      suggested,
    );
    if (answer === null) return;
    const slug = answer.trim();
    if (!slug) {
      setError(t("tools.cloneSlugRequired"));
      return;
    }
    setCloningSlug(tool.slug);
    try {
      const created = await apiFetch<Tool>(
        `/v1/tools/${encodeURIComponent(tool.slug)}/clone`,
        { method: "POST", body: jsonBody({ slug }) },
      );
      notifySuccess(t("tools.cloned", { name: created.name }));
      await loadTools();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCloningSlug(null);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) {
      return;
    }
    setDeleting(true);
    setDeleteError(null);
    try {
      const result = await apiFetch<ToolDeleteResult>(
        `/v1/tools/${encodeURIComponent(deleteTarget.slug)}`,
        { method: "DELETE" },
      );
      await loadTools();
      notifySuccess(
        result.detached_agents.length > 0
          ? t("tools.deletedDetached", {
              name: deleteTarget.name,
              agents: result.detached_agents.join(", "),
            })
          : t("tools.deleted", { name: deleteTarget.name }),
      );
      setDeleteTarget(null);
      setDeleteUsage(null);
    } catch (err) {
      setDeleteError(errorMessage(err));
    } finally {
      setDeleting(false);
    }
  };

  const contentTypeOptions = useMemo(
    () => Array.from(new Set([form.content_type, ...CONTENT_TYPES])).filter(Boolean),
    [form.content_type],
  );

  const total = builtinTools.length + customTools.length;
  const visibleListCount = filteredBuiltinTools.length + filteredCustomTools.length;

  if (editorRoute && !builderOpen) {
    return (
      <Stack gap="md">
        <PageBreadcrumbs
          items={[
            { label: t("tools.title"), to: "/tools" },
            { label: routeSlug ? routeSlug : t("tools.newTitle") },
          ]}
        />
        {error ? (
          <Alert color="red" title={t("common.loadError")}>
            {error}
          </Alert>
        ) : (
          <Group justify="center" p="xl">
            <Loader size="sm" />
          </Group>
        )}
      </Stack>
    );
  }

  if (builderOpen) {
    return (
      <Stack gap="md">
        <PageBreadcrumbs
          items={[
            { label: t("tools.title"), to: "/tools" },
            { label: editingTool ? editingTool.name : t("tools.newTitle") },
          ]}
        />
        <Group justify="space-between" align="center">
          <Title order={2}>
            {editingTool
              ? t("tools.editTitle", { name: editingTool.name })
              : t("tools.newTitle")}
          </Title>
          <Button variant="default" onClick={() => requestBuilderLeave(closeBuilder)}>
            {t("common.backToList")}
          </Button>
        </Group>

        <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="md">
          <Stack gap="sm">
          {formError ? (
            <Alert color="red" title={t("common.saveFailed")}>
              {formError}
            </Alert>
          ) : null}

          <Card withBorder bg="var(--mantine-color-default-hover)">
            <Stack gap="xs">
              <Text fw={600}>{t("tools.aiTitle")}</Text>
              <Text size="xs" c="dimmed">
                {t("tools.aiHint")}
              </Text>
              <Textarea
                {...NO_AUTOFILL}
                placeholder={t("tools.aiPlaceholder")}
                value={assistText}
                onChange={(event) => setAssistText(event.currentTarget.value)}
                minRows={2}
                autosize
              />
              <Group>
                <Button variant="light" onClick={() => void handleAssistTool()} loading={assistBusy}>
                  {t("tools.fillFields")}
                </Button>
              </Group>
              {assistHints.map((hint) => (
                <Text key={hint} size="xs" c="orange">
                  {hint}
                </Text>
              ))}
            </Stack>
          </Card>

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput
              {...NO_AUTOFILL}
              inputWrapperOrder={[...FIELD_ORDER]}
              label={t("common.name")}
              value={form.name}
              onChange={(event) => setField("name", event.currentTarget.value)}
              required
            />
            <TextInput
              {...NO_AUTOFILL}
              inputWrapperOrder={[...FIELD_ORDER]}
              label={t("common.slug")}
              description={
                editingTool
                  ? isSuperadmin
                    ? t("tools.slugChangeWarning")
                    : t("common.slugImmutable")
                  : t("common.slugHint")
              }
              value={form.slug}
              onChange={(event) => setField("slug", event.currentTarget.value)}
              readOnly={Boolean(editingTool) && !isSuperadmin}
              required
            />
          </SimpleGrid>

          <Textarea
            {...NO_AUTOFILL}
            label={t("common.description")}
            value={form.description}
            onChange={(event) => setField("description", event.currentTarget.value)}
            minRows={2}
            autosize
          />

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Select
              label={t("tools.method")}
              data={METHOD_OPTIONS}
              value={form.method}
              onChange={(value) => setField("method", (value as ToolMethod | null) ?? "GET")}
              allowDeselect={false}
            />
            <NumberInput
              {...NO_AUTOFILL}
              label="timeout_seconds"
              min={1}
              max={60}
              value={form.timeout_seconds}
              onChange={(value) => setField("timeout_seconds", value)}
            />
          </SimpleGrid>

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Select
              label={t("tools.outputBudget")}
              description={t("tools.outputBudgetHint")}
              data={[
                { value: "inherit", label: t("tools.outputInherit") },
                { value: "max", label: t("tools.outputMax") },
                { value: "custom", label: t("tools.outputCustom") },
              ]}
              value={form.output_mode}
              onChange={(value) =>
                setField(
                  "output_mode",
                  (value as ToolFormState["output_mode"] | null) ?? "inherit",
                )
              }
              allowDeselect={false}
            />
            {form.output_mode === "custom" ? (
              <NumberInput
                {...NO_AUTOFILL}
                label={t("tools.outputChars")}
                min={1000}
                max={2_000_000}
                step={1000}
                value={form.output_chars}
                onChange={(value) => setField("output_chars", value)}
              />
            ) : null}
          </SimpleGrid>

          <TransformEditor
            value={form.transform}
            onChange={(transform) => setField("transform", transform)}
            disabled={!canWrite}
          />

          <TextInput
            {...NO_AUTOFILL}
            label={t("tools.url")}
            description={t("tools.urlHint")}
            placeholder={t("tools.urlPlaceholder")}
            value={form.url}
            onChange={(event) => setField("url", event.currentTarget.value)}
            required
          />

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Textarea
              {...NO_AUTOFILL}
              label={t("tools.headers")}
              description={
                editingTool
                  ? editingTool.header_names.length
                    ? t("tools.headersHintEditSaved", {
                        names: editingTool.header_names.join(", "),
                      })
                    : t("tools.headersHintEditEmpty")
                  : t("tools.headersHintCreate")
              }
              value={form.headers}
              onChange={(event) => setField("headers", event.currentTarget.value)}
              minRows={4}
              autosize
              ff="monospace"
              placeholder={
                editingTool?.header_names.length
                  ? t("tools.headersKeepPlaceholder")
                  : t("tools.authPlaceholder")
              }
            />
            <Textarea
              {...NO_AUTOFILL}
              label={t("tools.query")}
              description={t("tools.queryHint")}
              value={form.query}
              onChange={(event) => setField("query", event.currentTarget.value)}
              minRows={4}
              autosize
              ff="monospace"
            />
          </SimpleGrid>

          <Textarea
            {...NO_AUTOFILL}
            label={t("tools.bodyTemplate")}
            description={t("tools.bodyTemplateHint")}
            value={form.body_template}
            onChange={(event) => setField("body_template", event.currentTarget.value)}
            minRows={4}
            autosize
            ff="monospace"
          />

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Select
              label="content_type"
              data={contentTypeOptions}
              value={form.content_type}
              onChange={(value) => setField("content_type", value ?? "application/json")}
              allowDeselect={false}
              searchable
            />
            <Switch
              label={t("tools.enabled")}
              description={t("tools.enabledHint")}
              mt="lg"
              checked={form.enabled}
              onChange={(event) => setField("enabled", event.currentTarget.checked)}
            />
          </SimpleGrid>

          <Group justify="space-between" mt="xs">
            <Text fw={600}>{t("tools.parameters")}</Text>
            <Group gap="xs">
              <Button size="xs" variant="light" onClick={addParam}>
                {t("tools.addParam")}
              </Button>
              <Button size="xs" variant="default" onClick={addDateRange}>
                {t("tools.addDateRange")}
              </Button>
            </Group>
          </Group>

          {form.parameters.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t("tools.noParams")}
            </Text>
          ) : (
            <Stack gap="sm">
              {form.parameters.map((param, index) => (
                <Card key={index} withBorder padding="sm">
                  <Stack gap="xs">
                    <SimpleGrid cols={{ base: 1, sm: 3 }}>
                      <TextInput
                        {...NO_AUTOFILL}
                        label={t("tools.paramName")}
                        value={param.name}
                        onChange={(event) => updateParam(index, "name", event.currentTarget.value)}
                        ff="monospace"
                      />
                      <Select
                        label={t("tools.paramType")}
                        data={PARAM_TYPE_OPTIONS}
                        value={param.type}
                        onChange={(value) =>
                          updateParam(index, "type", (value as ToolParamType | null) ?? "string")
                        }
                        allowDeselect={false}
                      />
                      <Switch
                        label={t("tools.paramRequired")}
                        mt="lg"
                        checked={param.required}
                        onChange={(event) =>
                          updateParam(index, "required", event.currentTarget.checked)
                        }
                      />
                    </SimpleGrid>
                    <TextInput
                      {...NO_AUTOFILL}
                      label={t("common.description")}
                      value={param.description}
                      onChange={(event) =>
                        updateParam(index, "description", event.currentTarget.value)
                      }
                    />
                    <Group align="flex-end" wrap="nowrap">
                      <TextInput
                        {...NO_AUTOFILL}
                        style={{ flex: 1 }}
                        label="enum"
                        description={t("tools.paramEnumHint")}
                        value={param.enum}
                        onChange={(event) => updateParam(index, "enum", event.currentTarget.value)}
                      />
                      <Button
                        size="xs"
                        variant="light"
                        color="red"
                        onClick={() => removeParam(index)}
                      >
                        {t("common.delete")}
                      </Button>
                    </Group>
                  </Stack>
                </Card>
              ))}
            </Stack>
          )}

          <Group mt="xs">
            <Button onClick={() => void handleSaveTool()} loading={saving}>
              {editingTool ? t("common.save") : t("common.create")}
            </Button>
            <Button variant="default" onClick={() => requestBuilderLeave(closeBuilder)}>
              {t("common.cancel")}
            </Button>
          </Group>
          </Stack>

          <Stack gap="sm">
          <Card withBorder>
            <Stack gap="xs">
              <Text fw={600}>{t("tools.testPanelTitle")}</Text>
              <Text size="xs" c="dimmed">
                {t("tools.testPanelHint")}
              </Text>
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <Textarea
                  {...NO_AUTOFILL}
                  label={t("tools.testParams")}
                  description={t("tools.testParamsHint")}
                  placeholder='{"city": "Минск"}'
                  value={testParams}
                  onChange={(event) => {
                    setParamsTouched(true);
                    setTestParams(event.currentTarget.value);
                  }}
                  autosize
                  minRows={3}
                  ff="monospace"
                />
                <Textarea
                  {...NO_AUTOFILL}
                  label={t("tools.testQuery")}
                  description={t("tools.testQueryHint")}
                  placeholder="K: V"
                  value={testQuery}
                  onChange={(event) => {
                    setQueryTouched(true);
                    setTestQuery(event.currentTarget.value);
                  }}
                  autosize
                  minRows={3}
                  ff="monospace"
                />
              </SimpleGrid>
              <Group>
                <Button onClick={() => void runTest()} loading={testBusy}>
                  {t("tools.runTest")}
                </Button>
              </Group>
              <Text size="xs" c="dimmed" mt="xs">
                {t("tools.aiTestHint")}
              </Text>
              <Textarea
                {...NO_AUTOFILL}
                placeholder={t("tools.aiTestPlaceholder")}
                value={aiPrompt}
                onChange={(event) => {
                  setPromptTouched(true);
                  setAiPrompt(event.currentTarget.value);
                }}
                minRows={2}
                autosize
              />
              <Group>
                <Button
                  variant="light"
                  onClick={() => void runAiTest()}
                  loading={aiBusy}
                  disabled={!aiPrompt.trim()}
                >
                  {t("tools.aiTestRun")}
                </Button>
                {aiBusy ? (
                  <Text size="xs" c="dimmed">
                    {t("tools.aiTestBusy")}
                  </Text>
                ) : null}
              </Group>
              {testError ? (
                <Alert color="red" title={t("common.error")}>
                  {testError}
                </Alert>
              ) : null}
              {aiPicked ? (
                <Code block style={{ fontSize: 11 }}>
                  {JSON.stringify(aiPicked, null, 2)}
                </Code>
              ) : null}
              {aiAnswer?.error ? (
                <Alert color="orange" title={t("tools.aiAnswerError")}>
                  {aiAnswer.error}
                </Alert>
              ) : null}
              {aiAnswer?.answer ? (
                <Stack gap={4}>
                  <Text size="xs" c="dimmed">
                    {t("tools.aiAnswer")}
                  </Text>
                  <ScrollArea mah={360} type="auto">
                    <Markdown>{aiAnswer.answer}</Markdown>
                  </ScrollArea>
                </Stack>
              ) : null}
              {aiCalls.length > 0 ? (
                <Stack gap={4}>
                  <UnstyledButton onClick={() => setAiLogsOpen((open) => !open)}>
                    <Text size="xs" c="blue">
                      {aiLogsOpen ? t("tools.aiLogsHide") : t("tools.aiLogsShow")} (
                      {aiCalls.length})
                    </Text>
                  </UnstyledButton>
                  <Collapse expanded={aiLogsOpen}>
                    <Stack gap="sm">
                      {aiCalls.map((call, index) => (
                        <Card key={`${call.stage}-${index}`} withBorder padding="xs">
                          <Stack gap={4}>
                            <Group gap="xs">
                              <Badge size="xs" variant="light">
                                {call.stage === "pick_args"
                                  ? t("tools.aiStagePick")
                                  : t("tools.aiStageAnalyze")}
                              </Badge>
                              {call.error ? (
                                <Badge size="xs" color="red" variant="light">
                                  error
                                </Badge>
                              ) : null}
                            </Group>
                            <Text size="xs" c="dimmed">
                              {t("tools.aiPrompt")}
                            </Text>
                            <ScrollArea h={180} type="auto">
                              <Code block style={{ fontSize: 11, whiteSpace: "pre-wrap" }}>
                                {call.prompt}
                              </Code>
                            </ScrollArea>
                            <Text size="xs" c="dimmed">
                              {t("tools.aiResponse")}
                            </Text>
                            {call.error ? (
                              <Text size="xs" c="red">
                                {call.error}
                              </Text>
                            ) : (
                              <ScrollArea h={180} type="auto">
                                <Code block style={{ fontSize: 11, whiteSpace: "pre-wrap" }}>
                                  {call.response ?? t("common.emptyDash")}
                                </Code>
                              </ScrollArea>
                            )}
                          </Stack>
                        </Card>
                      ))}
                    </Stack>
                  </Collapse>
                </Stack>
              ) : null}
              {testResult ? (
                <Stack gap="xs">
                  <Group gap="xs">
                    <Badge color={testResult.ok ? "green" : "red"} variant="light">
                      {testResult.ok ? "ok" : "fail"}
                    </Badge>
                    <Text size="xs" c="dimmed">
                      status: {testResult.status ?? t("common.emptyDash")}
                    </Text>
                    {testResult.shape ? (
                      <Text size="xs" c="dimmed">
                        {t("tools.shapeStats", {
                          rows: testResult.shape.rows,
                          total: testResult.shape.total_rows,
                          chars: testResult.shape.chars,
                          tokens: testResult.shape.est_tokens,
                        })}
                      </Text>
                    ) : null}
                  </Group>
                  {testResult.request_url ? (
                    <>
                      <Text size="xs" c="dimmed">
                        {t("tools.testRequest")}
                      </Text>
                      <Code block style={{ fontSize: 12, whiteSpace: "pre-wrap" }}>
                        {testResult.request_method
                          ? `${testResult.request_method} ${testResult.request_url}`
                          : testResult.request_url}
                      </Code>
                    </>
                  ) : null}
                  <ScrollArea mah={360} type="auto">
                    <Code block style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>
                      {testResult.output || t("tools.emptyResponse")}
                    </Code>
                  </ScrollArea>
                </Stack>
              ) : null}
            </Stack>
          </Card>

          </Stack>
        </SimpleGrid>
      </Stack>
    );
  }

  return (
    <Stack gap="md">
      <PageHeader
        title={t("tools.title")}
        count={pageSearch.trim() ? visibleListCount : total}
      >
        <TextInput
          {...NO_AUTOFILL}
          aria-label={t("common.search")}
          placeholder={t("common.pageSearchPlaceholder")}
          value={pageSearch}
          onChange={(event) => setPageSearch(event.currentTarget.value)}
          w={{ base: "100%", sm: 280 }}
          style={{ flex: "1 1 200px", minWidth: 180, maxWidth: 360 }}
        />
        <ViewToggle value={view} onChange={changeView} />
        <IconAction
          kind="refresh"
          label={t("common.refresh")}
          onClick={() => void loadTools()}
          loading={loading}
        />
        {canWrite ? (
          <Button
            variant="default"
            leftSection={<UploadIcon />}
            onClick={() => {
              setImportError(null);
              setImportOpen(true);
            }}
          >
            {t("common.import")}
          </Button>
        ) : null}
        <Button onClick={() => navigate("/tools/new")} leftSection={<PlusIcon />}>
          {t("tools.add")}
        </Button>
      </PageHeader>

      <Group justify="space-between" align="center" wrap="wrap">
        <Group gap="sm" wrap="wrap">
          <ScopeControl
            value={scope}
            onChange={(value) => setScope(value as "mine" | "shared" | "all")}
            options={scopeOptions}
          />
          <StatusFilter value={statusFilter} onChange={setStatusFilter} />
          <Group gap={4} wrap="nowrap">
            <SortSelect
              sort={sort}
              onChange={(nextSort) => {
                setSort(nextSort);
                setOrder("asc");
              }}
            />
            <SortDirectionButton
              order={order}
              onToggle={() => setOrder(order === "asc" ? "desc" : "asc")}
            />
          </Group>
        </Group>
      </Group>

      {error ? (
        <Alert color="red" title={t("common.loadError")}>
          {error}
        </Alert>
      ) : null}

      {loading ? (
        <Group justify="center" p="xl">
          <Loader size="sm" />
        </Group>
      ) : view === "table" ? (
        total > 0 && pageSearch.trim() && visibleListCount === 0 ? (
          <Text size="sm" c="dimmed">
            {t("tools.emptyFilter")}
          </Text>
        ) : (
        <Card withBorder padding={0}>
          <Table.ScrollContainer minWidth={960}>
            <Table striped highlightOnHover withTableBorder verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr>
                <SortableTh
                  field="name"
                  label={t("tools.columns.name")}
                  sort={sort}
                  order={order}
                  onSort={onSort}
                />
                <Table.Th w={120}>{t("tools.columns.source")}</Table.Th>
                <Table.Th miw={280}>{t("tools.columns.methodUrl")}</Table.Th>
                <Table.Th w={100}>{t("tools.columns.parameters")}</Table.Th>
                <Table.Th w={110}>{t("tools.columns.status")}</Table.Th>
                <SortableTh
                  field="updated"
                  label={t("common.updated")}
                  sort={sort}
                  order={order}
                  onSort={onSort}
                />
                <Table.Th w={230} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {filteredCustomTools.map((tool) => (
                <Table.Tr key={tool.id ?? tool.slug}>
                  <Table.Td>
                    <Anchor component={Link} to={`/tools/${encodeURIComponent(tool.slug)}`} size="sm">
                      {tool.name}
                    </Anchor>
                    <Text size="xs" c="dimmed" lineClamp={2}>
                      {tool.description}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="blue.4">
                      {t("tools.sourceCustom")}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={6} wrap="nowrap" mb={2}>
                      <Badge size="sm" variant="outline">
                        {tool.method}
                      </Badge>
                      <Code style={{ fontSize: 11 }}>{tool.slug}</Code>
                    </Group>
                    <Text
                      size="xs"
                      c="dimmed"
                      lineClamp={1}
                      title={tool.url}
                      style={{ overflowWrap: "anywhere", wordBreak: "break-word" }}
                    >
                      {tool.url}
                    </Text>
                  </Table.Td>
                  <Table.Td>{tool.parameters?.length ?? 0}</Table.Td>
                  <Table.Td>
                    <Stack gap={2}>
                      {tool.enabled ? null : (
                        <Badge size="xs" variant="light" color="orange">
                          {t("tools.disabledLong")}
                        </Badge>
                      )}
                      {canEditTool(tool) ? (
                        <PublishSwitch
                          published={tool.status === "published"}
                          busy={publishingSlug === tool.slug}
                          onChange={() => void handleToggleToolPublished(tool)}
                        />
                      ) : (
                        <StatusBadge status={tool.status} />
                      )}
                    </Stack>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs">{formatDate(tool.updated_at)}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={6} justify="flex-end" wrap="nowrap">
                      <IconAction
                        kind="export"
                        label={t("common.export")}
                        onClick={() => {
                          setExportError(null);
                          setExportTarget(tool);
                        }}
                      />
                      {canEditTool(tool) ? (
                        <IconAction
                          kind="copy"
                          label={t("common.clone")}
                          onClick={() => void handleCloneTool(tool)}
                          loading={cloningSlug === tool.slug}
                        />
                      ) : null}
                      {canEditTool(tool) ? (
                        <IconAction
                          kind="edit"
                          label={t("common.edit")}
                          onClick={() => openEditRoute(tool)}
                        />
                      ) : null}
                      {canEditTool(tool) ? (
                        <IconAction
                          kind="delete"
                          label={t("common.delete")}
                          onClick={() => askDeleteTool(tool)}
                        />
                      ) : null}
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
              {filteredBuiltinTools.map((tool) => (
                <Table.Tr key={tool.name}>
                  <Table.Td>
                    <Text size="sm" ff="monospace">
                      {tool.name}
                    </Text>
                    <Text size="xs" c="dimmed" lineClamp={2}>
                      {tool.description}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {t("tools.sourceBuiltin")}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {t("common.emptyDash")}
                    </Text>
                  </Table.Td>
                  <Table.Td>{paramsCount(tool.parameters)}</Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {t("tools.alwaysAvailable")}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={6} justify="flex-end">
                      <IconAction
                        kind="schema"
                        label={t("tools.schemaParams")}
                        onClick={() => setSchemaTool(tool)}
                      />
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
        )
      ) : (
        <Stack gap="md">
          <Group gap="sm">
            <Text fw={600}>{t("tools.customSection")}</Text>
            <Badge variant="light">
              {pageSearch.trim() ? filteredCustomTools.length : customTools.length}
            </Badge>
          </Group>

          {customTools.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t("tools.customEmpty")}
            </Text>
          ) : filteredCustomTools.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t("tools.emptyFilter")}
            </Text>
          ) : (
            <SimpleGrid cols={{ base: 1, md: 2, xl: 3 }} spacing="md">
              {filteredCustomTools.map((tool) => (
                <CustomToolCard
                  key={tool.id ?? tool.slug}
                  tool={tool}
                  canEdit={canEditTool(tool)}
                  onOpen={openEditRoute}
                  onEdit={openEditRoute}
                  onPublish={(item) => void handleToggleToolPublished(item)}
                  onClone={(item) => void handleCloneTool(item)}
                  onDelete={askDeleteTool}
                  onExport={(item) => {
                    setExportError(null);
                    setExportTarget(item);
                  }}
                />
              ))}
            </SimpleGrid>
          )}

          <Group gap="sm" mt="xs">
            <Text fw={600}>{t("tools.builtinSection")}</Text>
            <Badge variant="light">
              {pageSearch.trim() ? filteredBuiltinTools.length : builtinTools.length}
            </Badge>
          </Group>

          {builtinTools.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t("tools.builtinEmpty")}
            </Text>
          ) : filteredBuiltinTools.length === 0 ? (
            <Text size="sm" c="dimmed">
              {t("tools.emptyFilter")}
            </Text>
          ) : (
            <SimpleGrid cols={{ base: 1, sm: 2, md: 3, xl: 4 }} spacing="sm">
              {filteredBuiltinTools.map((tool) => (
                <Card key={tool.name} withBorder padding="sm">
                  <Stack gap={6}>
                    <Group justify="space-between" gap="xs" wrap="nowrap">
                      <Text fw={600} ff="monospace" size="sm">
                        {tool.name}
                      </Text>
                      <Badge variant="light" size="xs">
                        {t("tools.paramsShort", { count: paramsCount(tool.parameters) })}
                      </Badge>
                    </Group>
                    <Text size="xs" c="dimmed" lineClamp={2}>
                      {tool.description || t("common.noDescription")}
                    </Text>
                    <Group justify="flex-end">
                      <IconAction
                        kind="schema"
                        label={t("tools.schemaParams")}
                        onClick={() => setSchemaTool(tool)}
                      />
                    </Group>
                  </Stack>
                </Card>
              ))}
            </SimpleGrid>
          )}
        </Stack>
      )}

      <Modal
        opened={schemaTool !== null}
        onClose={() => setSchemaTool(null)}
        title={
          schemaTool
            ? t("tools.schemaTitle", { name: schemaTool.name })
            : t("tools.schemaShort")
        }
        size="lg"
      >
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            {schemaTool?.description || t("common.noDescription")}
          </Text>
          <Code block style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>
            {JSON.stringify(schemaTool?.parameters ?? {}, null, 2)}
          </Code>
        </Stack>
      </Modal>

      <Modal
        opened={deleteTarget !== null}
        onClose={() => {
          setDeleteTarget(null);
          setDeleteUsage(null);
        }}
        title={t("tools.deleteTitle")}
        size="sm"
      >
        <Stack gap="sm">
          <Text size="sm">
            {deleteTarget ? t("tools.deleteBody", { name: deleteTarget.name }) : ""}
          </Text>
          {deleteUsage === null ? (
            <Text size="sm" c="dimmed">
              {t("tools.deleteChecking")}
            </Text>
          ) : deleteUsage.total > 0 ? (
            <Alert color="orange" title={t("tools.deleteInUse", { total: deleteUsage.total })}>
              <Text size="sm">{t("tools.deleteDetachHint")}</Text>
              <Text size="sm" mt={4}>
                {deleteUsage.agents
                  .map((agent) =>
                    agent.published_version
                      ? t("tools.publishedAgent", {
                          slug: agent.slug,
                          version: agent.published_version,
                        })
                      : t("tools.draftAgent", { slug: agent.slug }),
                  )
                  .join(", ")}
              </Text>
            </Alert>
          ) : (
            <Text size="sm" c="dimmed">
              {t("tools.deleteUnused")}
            </Text>
          )}
          {deleteError ? (
            <Alert color="red" title={t("common.deleteFailed")}>
              {deleteError}
            </Alert>
          ) : null}
          <Group justify="flex-end">
            <Button
              variant="default"
              onClick={() => {
                setDeleteTarget(null);
                setDeleteUsage(null);
              }}
            >
              {t("common.cancel")}
            </Button>
            <Button color="red" onClick={() => void handleDelete()} loading={deleting}>
              {t("common.delete")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <EntityExportModal
        opened={exportTarget !== null}
        title={t("common.export")}
        allowSecrets={isSuperadmin}
        busy={exportBusy}
        error={exportError}
        onClose={() => setExportTarget(null)}
        onConfirm={(includeSecrets) => void runExport(includeSecrets)}
      />

      <EntityImportModal
        opened={importOpen}
        title={t("common.importTitle")}
        hint={t("common.importHint")}
        busy={importBusy}
        error={importError}
        onClose={() => setImportOpen(false)}
        onSubmit={(data) => void importTool(data)}
      />
    </Stack>
  );
}
