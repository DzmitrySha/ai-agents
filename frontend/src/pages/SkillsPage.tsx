import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Code,
  Drawer,
  Group,
  Loader,
  Modal,
  ScrollArea,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Textarea,
  Title,
  Tabs,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { apiFetch, asItems, errorMessage, jsonBody } from "../api";
import { roleOf, useSession } from "../components/AppLayout";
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
import {
  IconAction,
  PageHeader,
  PageSearch,
  readViewMode,
  saveViewMode,
  ViewToggle,
  type ViewMode,
} from "../components/PageHeader";
import { PlusIcon, UploadIcon } from "../components/icons";
import { EntityImportModal } from "../components/EntityImportModal";
import { downloadJson } from "../download";
import { formatDate } from "../format";
import { PageBreadcrumbs } from "../components/PageBreadcrumbs";
import type {
  EntityImportResult,
  InstalledSkill,
  InstalledSkillList,
  Skill,
  SkillDetail,
  SkillFile,
  SkillList,
  SkillLocalFileEntry,
  SkillLocalImportResult,
  SkillSuggestion,
  SkillBundle,
} from "../types";
import { useBaselineDirty, useUnsavedGuard } from "../unsavedChanges";

const EMPTY_SKILL_DRAFT = { name: "", slug: "", description: "", content: "" };
const SKILLS_SH_URL = "https://skills.sh/";

/** Навыки: свой SKILL.md, импорт с skills.sh / с компьютера, просмотр, удаление. */
export function SkillsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const { slug: routeSlug } = useParams<{ slug: string }>();
  const isNewRoute = location.pathname === "/skills/new";
  const editorRoute = Boolean(routeSlug) || isNewRoute;
  const me = useSession();
  const canWrite = roleOf(me) !== "user";
  const isSuperadmin = me.user.is_superadmin;
  const scopeOptions: { label: string; value: "mine" | "shared" | "all" }[] = [
    ...(isSuperadmin ? [{ label: t("agents.scopes.all"), value: "all" as const }] : []),
    { label: t("agents.scopes.shared"), value: "shared" },
    ...(canWrite ? [{ label: t("agents.scopes.owned"), value: "mine" as const }] : []),
  ];
  const [scope, setScope] = useState<"mine" | "shared" | "all">(
    isSuperadmin ? "all" : canWrite ? "mine" : "shared",
  );
  const [skills, setSkills] = useState<Skill[]>([]);
  const [view, setView] = useState<ViewMode>(() => readViewMode("skills"));
  const [importOpen, setImportOpen] = useState(false);
  const [bundleImportOpen, setBundleImportOpen] = useState(false);
  const [bundleImportBusy, setBundleImportBusy] = useState(false);
  const [bundleImportError, setBundleImportError] = useState<string | null>(null);
  const [mode, setMode] = useState<string | null>("manual");
  const [draft, setDraft] = useState(EMPTY_SKILL_DRAFT);
  const [editing, setEditing] = useState<{ slug: string; source: string } | null>(null);
  const [assistPrompt, setAssistPrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [savingSkill, setSavingSkill] = useState(false);
  const [skillFormError, setSkillFormError] = useState<string | null>(null);
  const [assistHints, setAssistHints] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [publishingSlug, setPublishingSlug] = useState<string | null>(null);
  const [cloningSlug, setCloningSlug] = useState<string | null>(null);
  const [exportingSlug, setExportingSlug] = useState<string | null>(null);
  const [sort, setSort] = useState<CatalogSort>("name");
  const [order, setOrder] = useState<CatalogOrder>("asc");
  const [statusFilter, setStatusFilter] = useState<"all" | "published" | "draft">("all");

  const [importUrl, setImportUrl] = useState("");
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [localImporting, setLocalImporting] = useState(false);
  const [localImportError, setLocalImportError] = useState<string | null>(null);
  const [localPending, setLocalPending] = useState<SkillLocalFileEntry[]>([]);
  const [installedSkills, setInstalledSkills] = useState<InstalledSkill[]>([]);
  const [installedRoots, setInstalledRoots] = useState<string[]>([]);
  const [installedLoading, setInstalledLoading] = useState(false);
  const [installedError, setInstalledError] = useState<string | null>(null);
  const [installingPath, setInstallingPath] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);

  const [filter, setFilter] = useState("");

  const skillModalDraft = { draft, assistPrompt, importUrl };
  const { dirty: skillDirty, captureBaseline: captureSkill } = useBaselineDirty(
    skillModalDraft,
    importOpen && canWrite,
  );

  useAssistForm(
    "skill",
    importOpen
      ? {
          page_search: filter,
          name: draft.name,
          slug: draft.slug,
          description: draft.description,
          content: draft.content,
          taken_slugs: skills.map((skill) => skill.slug),
        }
      : { page_search: filter, taken_slugs: skills.map((skill) => skill.slug) },
    (fields) => {
      const { page_search: _ps, ...rest } = fields;
      const next = { ...draft };
      let touched = false;
      for (const key of ["name", "slug", "description", "content"] as const) {
        const value = rest[key];
        if (typeof value === "string" && (value.trim() || key === "description" || key === "content")) {
          if (key === "slug" && editing) {
            continue;
          }
          next[key] = value;
          touched = true;
        }
      }
      if (!touched) {
        return Object.keys(rest).length === 0 ? null : t("skills.noFieldsFromModel");
      }
      if (!importOpen) {
        captureSkill({
          draft: EMPTY_SKILL_DRAFT,
          assistPrompt: "",
          importUrl: "",
        });
      }
      setDraft(next);
      setMode("manual");
      setImportOpen(true);
      return null;
    },
    (query) => {
      setFilter(query);
      return null;
    },
  );

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [deleteTarget, setDeleteTarget] = useState<Skill | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setSkills(
        asItems(
          await apiFetch<SkillList>(
            `/v1/skills?scope=${scope}&sort=${sort}&order=${order}&status=${statusFilter}`,
          ),
        ),
      );
    } catch (err) {
      setError(errorMessage(err));
      setSkills([]);
    } finally {
      setLoading(false);
    }
  }, [scope, sort, order, statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const onSort = (field: CatalogSort) => {
    if (sort === field) {
      setOrder(order === "asc" ? "desc" : "asc");
    } else {
      setSort(field);
      setOrder("asc");
    }
  };

  const canEditSkill = (skill: Skill) =>
    isSuperadmin || skill.created_by === me.user.id || skill.owner_id === me.user.id;

  const handleToggleSkillPublished = async (skill: Skill) => {
    const publish = skill.status !== "published";
    setPublishingSlug(skill.slug);
    try {
      await apiFetch<SkillDetail>(
        `/v1/skills/${encodeURIComponent(skill.slug)}/${publish ? "publish" : "unpublish"}`,
        { method: "POST" },
      );
      notifySuccess(
        publish
          ? t("skills.published", { name: skill.name })
          : t("skills.unpublished", { name: skill.name }),
      );
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPublishingSlug(null);
    }
  };

  const importSkill = async (url: string) => {
    const value = url.trim();
    if (!value) {
      setImportError(t("skills.importUrlRequired"));
      return;
    }
    setImporting(true);
    setImportError(null);
    try {
      const imported = await apiFetch<SkillDetail>("/v1/skills/import", {
        method: "POST",
        body: jsonBody({ url: value }),
      });
      notifySuccess(t("skills.imported", { name: imported.name }));
      setImportUrl("");
      await load();
      if (mode === "import") {
        await loadInstalled();
      }
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setImporting(false);
    }
  };

  const importSkillBundle = async (data: unknown) => {
    setBundleImportBusy(true);
    setBundleImportError(null);
    try {
      await apiFetch<EntityImportResult>("/v1/skills/import-bundle", {
        method: "POST",
        body: jsonBody(data),
      });
      notifySuccess(t("common.importDone"));
      setBundleImportOpen(false);
      await load();
    } catch (err) {
      setBundleImportError(errorMessage(err));
    } finally {
      setBundleImportBusy(false);
    }
  };

  const applyLocalImportResult = async (result: SkillLocalImportResult) => {
    const names = result.items.map((item) => item.name).join(", ");
    const parts = [
      result.created ? t("skills.importStatsCreated", { count: result.created }) : null,
      result.updated ? t("skills.importStatsUpdated", { count: result.updated }) : null,
      result.skipped.length
        ? t("skills.importStatsSkipped", { count: result.skipped.length })
        : null,
    ].filter(Boolean);
    const partsJoined = parts.join(", ");
    notifySuccess(
      result.items.length === 1
        ? t("skills.importSingle", { name: result.items[0].name, parts: partsJoined })
        : t("skills.importMulti", { parts: partsJoined, names }),
    );
    setLocalPending([]);
    setLocalImportError(null);
    await load();
  };

  const loadInstalled = useCallback(async () => {
    setInstalledLoading(true);
    setInstalledError(null);
    try {
      const data = await apiFetch<InstalledSkillList>("/v1/skills/installed");
      setInstalledSkills(data.items ?? []);
      setInstalledRoots(data.roots ?? []);
    } catch (err) {
      setInstalledError(errorMessage(err));
      setInstalledSkills([]);
    } finally {
      setInstalledLoading(false);
    }
  }, []);

  useEffect(() => {
    if (importOpen && mode === "import" && canWrite) {
      void loadInstalled();
    }
  }, [importOpen, mode, canWrite, loadInstalled]);

  const addInstalledSkill = async (item: InstalledSkill) => {
    setInstallingPath(item.path);
    setInstalledError(null);
    try {
      const result = await apiFetch<SkillLocalImportResult>("/v1/skills/import-local", {
        method: "POST",
        body: jsonBody({ path: item.path }),
      });
      await applyLocalImportResult(result);
      await loadInstalled();
    } catch (err) {
      setInstalledError(errorMessage(err));
    } finally {
      setInstallingPath(null);
    }
  };

  const clearFileInputs = () => {
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
    if (folderInputRef.current) {
      folderInputRef.current.value = "";
    }
  };

  const clearLocalPending = () => {
    setLocalPending([]);
    setLocalImportError(null);
    clearFileInputs();
  };

  const pickBrowserFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) {
      return;
    }
    const entries: SkillLocalFileEntry[] = [];
    for (const file of Array.from(fileList)) {
      const relative =
        (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
      if (!/\.(md|txt|json|ya?ml|toml)$/i.test(relative)) {
        continue;
      }
      entries.push({ path: relative.replace(/\\/g, "/"), content: await file.text() });
    }
    clearFileInputs();
    if (entries.length === 0) {
      setLocalPending([]);
      setLocalImportError(t("skills.noSkillMd"));
      return;
    }
    setLocalImportError(null);
    setLocalPending(entries);
  };

  const confirmLocalImport = async () => {
    if (localPending.length === 0) {
      setLocalImportError(t("skills.pickFirst"));
      return;
    }
    setLocalImporting(true);
    setLocalImportError(null);
    try {
      const result = await apiFetch<SkillLocalImportResult>("/v1/skills/import-local", {
        method: "POST",
        body: jsonBody({ entries: localPending }),
      });
      await applyLocalImportResult(result);
    } catch (err) {
      setLocalImportError(errorMessage(err));
    } finally {
      setLocalImporting(false);
    }
  };

  useEffect(() => {
    if (!editorRoute && importOpen) {
      setImportOpen(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editorRoute]);

  useEffect(() => {
    if (routeSlug) {
      apiFetch<SkillDetail>(`/v1/skills/${encodeURIComponent(routeSlug)}`)
        .then((detail) => {
          setEditing({ slug: detail.slug, source: detail.source });
          const next = {
            draft: {
              name: detail.name,
              slug: detail.slug,
              description: detail.description,
              content: detail.content,
            },
            assistPrompt: "",
            importUrl: "",
          };
          setDraft(next.draft);
          setAssistPrompt("");
          setImportUrl("");
          setAssistHints([]);
          setSkillFormError(null);
          setMode("manual");
          captureSkill(next);
          setImportOpen(true);
        })
        .catch((err) => setError(errorMessage(err)));
    } else if (isNewRoute) {
      openCreate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeSlug, isNewRoute]);

  const changeView = (value: ViewMode) => {
    setView(value);
    saveViewMode("skills", value);
  };

  const closeSkillModal = () => {
    clearLocalPending();
    setImportOpen(false);
    if (editorRoute) {
      navigate("/skills");
    }
  };

  const openSkillRoute = (skill: Skill) =>
    navigate(`/skills/${encodeURIComponent(skill.slug)}`);
  const openSkillEditorRoute = () => navigate("/skills/new");

  const openCreate = () => {
    setEditing(null);
    const next = {
      draft: EMPTY_SKILL_DRAFT,
      assistPrompt: "",
      importUrl: "",
    };
    setDraft(next.draft);
    setAssistPrompt(next.assistPrompt);
    setImportUrl(next.importUrl);
    setAssistHints([]);
    setSkillFormError(null);
    clearLocalPending();
    setMode("manual");
    captureSkill(next);
    setImportOpen(true);
  };

  const generateSkill = async () => {
    const description = assistPrompt.trim();
    if (description.length < 3) {
      setSkillFormError(t("skills.describeRequired"));
      return;
    }
    setGenerating(true);
    setSkillFormError(null);
    setAssistHints([]);
    try {
      const result = await apiFetch<SkillSuggestion>("/v1/assist/skill", {
        method: "POST",
        body: jsonBody({ description }),
      });
      setDraft({
        name: result.name,
        slug: editing?.slug ?? result.slug,
        description: result.description,
        content: result.content,
      });
      setAssistHints([...(result.notes ? [result.notes] : []), ...result.warnings]);
    } catch (err) {
      setSkillFormError(errorMessage(err));
    } finally {
      setGenerating(false);
    }
  };

  const persistManualSkill = async () => {
    if (!draft.name.trim()) {
      throw new Error(t("skills.nameRequired"));
    }
    if (!draft.content.trim()) {
      throw new Error(t("skills.contentRequired"));
    }
    if (editing) {
      await apiFetch<SkillDetail>(`/v1/skills/${encodeURIComponent(editing.slug)}`, {
        method: "PATCH",
        body: jsonBody({ description: draft.description, content: draft.content }),
      });
      notifySuccess(t("skills.saved", { name: draft.name }));
    } else {
      const created = await apiFetch<SkillDetail>("/v1/skills", {
        method: "POST",
        body: jsonBody({
          name: draft.name.trim(),
          slug: draft.slug.trim() || null,
          description: draft.description,
          content: draft.content,
        }),
      });
      notifySuccess(t("skills.created", { name: created.name }));
    }
    captureSkill({ draft, assistPrompt, importUrl });
    allowSkillNavigation();
    closeSkillModal();
    await load();
  };

  const saveManualSkill = async () => {
    setSavingSkill(true);
    setSkillFormError(null);
    try {
      await persistManualSkill();
    } catch (err) {
      setSkillFormError(errorMessage(err));
    } finally {
      setSavingSkill(false);
    }
  };

  const {
    requestLeave: requestSkillLeave,
    allowNextNavigation: allowSkillNavigation,
  } = useUnsavedGuard(
    "skill-modal",
    importOpen && canWrite && skillDirty,
    mode === "manual"
      ? async () => {
          setSkillFormError(null);
          try {
            await persistManualSkill();
          } catch (err) {
            setSkillFormError(errorMessage(err));
            throw err;
          }
        }
      : undefined,
  );

  const openSkill = async (skill: Skill) => {
    setDrawerOpen(true);
    setDetail(null);
    setDetailError(null);
    setDetailLoading(true);
    try {
      setDetail(await apiFetch<SkillDetail>(`/v1/skills/${encodeURIComponent(skill.slug)}`));
    } catch (err) {
      setDetailError(errorMessage(err));
    } finally {
      setDetailLoading(false);
    }
  };

  const exportSkill = async (skill: Skill) => {
    setExportingSlug(skill.slug);
    setError(null);
    try {
      const bundle = await apiFetch<SkillBundle>(
        `/v1/skills/${encodeURIComponent(skill.slug)}/export`,
      );
      downloadJson(`${skill.slug}.skill.json`, bundle);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setExportingSlug(null);
    }
  };

  const handleCloneSkill = async (skill: Skill) => {
    setCloningSlug(skill.slug);
    try {
      const created = await apiFetch<SkillDetail>(
        `/v1/skills/${encodeURIComponent(skill.slug)}/clone`,
        { method: "POST" },
      );
      notifySuccess(t("skills.cloned", { name: created.name }));
      await load();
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
      await apiFetch<void>(`/v1/skills/${encodeURIComponent(deleteTarget.slug)}`, {
        method: "DELETE",
      });
      notifySuccess(t("skills.deleted", { name: deleteTarget.name }));
      setDeleteTarget(null);
      await load();
    } catch (err) {
      setDeleteError(errorMessage(err));
    } finally {
      setDeleting(false);
    }
  };

  const needle = filter.trim().toLowerCase();
  const visible = needle
    ? skills.filter((skill) =>
        [skill.name, skill.slug, skill.description]
          .filter(Boolean)
          .some((value) => String(value).toLowerCase().includes(needle)),
      )
    : skills;

  if (editorRoute && !importOpen) {
    return (
      <Stack gap="md">
        <PageBreadcrumbs
          items={[
            { label: t("skills.title"), to: "/skills" },
            { label: routeSlug ? routeSlug : t("skills.addTitle") },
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

  if (importOpen) {
    return (
      <Stack gap="md">
        <PageBreadcrumbs
          items={[
            { label: t("skills.title"), to: "/skills" },
            { label: editing ? draft.name : t("skills.addTitle") },
          ]}
        />
        <Group justify="space-between" align="center">
          <Title order={2}>
            {editing ? t("skills.editTitle", { name: draft.name }) : t("skills.addTitle")}
          </Title>
          <Button variant="default" onClick={() => requestSkillLeave(closeSkillModal)}>
            {t("common.backToList")}
          </Button>
        </Group>

        <Tabs value={mode} onChange={setMode}>
          <Tabs.List>
            <Tabs.Tab value="manual">{t("skills.tabs.manual")}</Tabs.Tab>
            <Tabs.Tab value="import" disabled={Boolean(editing)}>
              {t("skills.tabs.import")}
            </Tabs.Tab>
            <Tabs.Tab value="local" disabled={Boolean(editing)}>
              {t("skills.tabs.local")}
            </Tabs.Tab>
          </Tabs.List>

          <Tabs.Panel value="manual" pt="md">
            <Stack gap="sm">
              {skillFormError ? (
                <Alert color="red" title={t("common.saveFailed")}>
                  {skillFormError}
                </Alert>
              ) : null}

              <Card withBorder bg="var(--mantine-color-default-hover)">
                <Stack gap="xs">
                  <Text fw={600}>{t("skills.aiTitle")}</Text>
                  <Text size="xs" c="dimmed">
                    {t("skills.aiHint")}
                  </Text>
                  <Textarea
                    {...NO_AUTOFILL}
                    placeholder={t("skills.aiPlaceholder")}
                    value={assistPrompt}
                    onChange={(event) => setAssistPrompt(event.currentTarget.value)}
                    minRows={2}
                    autosize
                  />
                  <Group>
                    <Button
                      variant="light"
                      onClick={() => void generateSkill()}
                      loading={generating}
                    >
                      {t("common.generate")}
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
                  value={draft.name}
                  onChange={(event) => {
                    const value = event.currentTarget.value;
                    setDraft((prev) => ({ ...prev, name: value }));
                  }}
                  required
                />
                <TextInput
                  {...NO_AUTOFILL}
                  inputWrapperOrder={[...FIELD_ORDER]}
                  label={t("common.slug")}
                  description={t("skills.slugHint")}
                  value={draft.slug}
                  readOnly={Boolean(editing)}
                  onChange={(event) => {
                    const value = event.currentTarget.value;
                    setDraft((prev) => ({ ...prev, slug: value }));
                  }}
                />
              </SimpleGrid>
              <TextInput
                {...NO_AUTOFILL}
                label={t("common.description")}
                value={draft.description}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  setDraft((prev) => ({ ...prev, description: value }));
                }}
              />

              <Textarea
                {...NO_AUTOFILL}
                label={t("skills.contentLabel")}
                description={t("skills.contentHint")}
                value={draft.content}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  setDraft((prev) => ({ ...prev, content: value }));
                }}
                minRows={14}
                autosize
                ff="monospace"
              />
              <Group>
                <Button onClick={() => void saveManualSkill()} loading={savingSkill}>
                  {editing ? t("common.save") : t("common.create")}
                </Button>
                <Button variant="default" onClick={() => requestSkillLeave(closeSkillModal)}>
                  {t("common.cancel")}
                </Button>
              </Group>
            </Stack>
          </Tabs.Panel>

          <Tabs.Panel value="import" pt="md">
            <Card withBorder>
              <Stack gap="sm">
                <Text fw={600}>{t("skills.importUrlTitle")}</Text>
                <Text size="sm" c="dimmed">
                  {t("skills.importUrlHint")}{" "}
                  <Anchor href={SKILLS_SH_URL} target="_blank" rel="noreferrer">
                    skills.sh
                  </Anchor>
                </Text>
                <Group align="flex-end" wrap="nowrap">
                  <TextInput
                    {...NO_AUTOFILL}
                    style={{ flex: 1 }}
                    label={t("skills.importUrlLabel")}
                    placeholder="https://skills.sh/owner/repo/skill"
                    value={importUrl}
                    onChange={(event) => setImportUrl(event.currentTarget.value)}
                  />
                  <Button onClick={() => void importSkill(importUrl)} loading={importing}>
                    {t("skills.importButton")}
                  </Button>
                </Group>
                {importError ? (
                  <Alert color="red" title={t("skills.importFailed")}>
                    {importError}
                  </Alert>
                ) : null}
              </Stack>
            </Card>

            <Card withBorder mt="md">
              <Stack gap="sm">
                <Group justify="space-between" align="center">
                  <Text fw={600}>{t("skills.installedTitle")}</Text>
                  <Button
                    variant="subtle"
                    size="xs"
                    loading={installedLoading}
                    onClick={() => void loadInstalled()}
                  >
                    {t("common.refresh")}
                  </Button>
                </Group>
                <Text size="sm" c="dimmed">
                  {t("skills.installedHint", {
                    roots: installedRoots.join(", ") || "—",
                  })}
                </Text>
                {installedError ? (
                  <Alert color="red" title={t("skills.importFailed")}>
                    {installedError}
                  </Alert>
                ) : null}
                {installedLoading ? (
                  <Group justify="center" p="sm">
                    <Loader size="sm" />
                  </Group>
                ) : installedSkills.length === 0 ? (
                  <Text size="sm" c="dimmed">
                    {t("skills.installedEmpty")}
                  </Text>
                ) : (
                  <ScrollArea mah={320} type="auto">
                    <Table striped highlightOnHover verticalSpacing="xs">
                      <Table.Tbody>
                        {installedSkills.map((item) => (
                          <Table.Tr key={item.path}>
                            <Table.Td>
                              <Text size="sm" fw={600}>
                                {item.name}
                              </Text>
                              {item.description ? (
                                <Text size="xs" c="dimmed" lineClamp={2}>
                                  {item.description}
                                </Text>
                              ) : null}
                            </Table.Td>
                            <Table.Td style={{ width: 160 }}>
                              <Code>{item.slug}</Code>
                            </Table.Td>
                            <Table.Td style={{ width: 120, textAlign: "right" }}>
                              {item.status === "conflict" ? (
                                <Badge variant="light">
                                  {t("skills.installedExists")}
                                </Badge>
                              ) : item.status === "installed" ? (
                                <Button
                                  size="xs"
                                  variant="default"
                                  loading={installingPath === item.path}
                                  disabled={!canWrite}
                                  onClick={() => void addInstalledSkill(item)}
                                >
                                  {t("skills.installedUpdate")}
                                </Button>
                              ) : (
                                <Button
                                  size="xs"
                                  loading={installingPath === item.path}
                                  disabled={!canWrite}
                                  onClick={() => void addInstalledSkill(item)}
                                >
                                  {t("skills.installedAdd")}
                                </Button>
                              )}
                            </Table.Td>
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  </ScrollArea>
                )}
              </Stack>
            </Card>
          </Tabs.Panel>

          <Tabs.Panel value="local" pt="md">
            <Card withBorder>
              <Stack gap="sm">
                <Text fw={600}>{t("skills.localTitle")}</Text>
                <Text size="sm" c="dimmed">
                  {t("skills.localHint")}
                </Text>
                <Group gap="sm">
                  <Button
                    variant="light"
                    disabled={localImporting}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    {t("skills.pickFile")}
                  </Button>
                  <Button
                    variant="light"
                    disabled={localImporting}
                    onClick={() => folderInputRef.current?.click()}
                  >
                    {t("skills.pickFolder")}
                  </Button>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".md,text/markdown,text/plain"
                    multiple
                    hidden
                    onChange={(event) => void pickBrowserFiles(event.currentTarget.files)}
                  />
                  <input
                    ref={(node) => {
                      folderInputRef.current = node;
                      if (node) {
                        node.setAttribute("webkitdirectory", "");
                        node.setAttribute("directory", "");
                      }
                    }}
                    type="file"
                    hidden
                    multiple
                    onChange={(event) => void pickBrowserFiles(event.currentTarget.files)}
                  />
                </Group>
                {localPending.length > 0 ? (
                  <Alert color="blue" title={t("skills.readyToImport")}>
                    <Stack gap="xs">
                      <Text size="sm">
                        {t("skills.selectedFiles", { count: localPending.length })}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {localPending.length <= 10
                          ? localPending.map((entry) => entry.path).join(", ")
                          : `${localPending
                              .slice(0, 8)
                              .map((entry) => entry.path)
                              .join(", ")}… (+${localPending.length - 8})`}
                      </Text>
                      <Group gap="sm">
                        <Button onClick={() => void confirmLocalImport()} loading={localImporting}>
                          {t("skills.importButton")}
                        </Button>
                        <Button
                          variant="default"
                          disabled={localImporting}
                          onClick={clearLocalPending}
                        >
                          {t("common.reset")}
                        </Button>
                      </Group>
                    </Stack>
                  </Alert>
                ) : null}
                {localImportError ? (
                  <Alert color="red" title={t("skills.importFailed")}>
                    {localImportError}
                  </Alert>
                ) : null}
              </Stack>
            </Card>
          </Tabs.Panel>

        </Tabs>
      </Stack>
    );
  }

  return (
    <Stack gap="md">
      <PageHeader title={t("skills.title")} count={skills.length}>
        <PageSearch value={filter} onChange={setFilter} />
        <ViewToggle value={view} onChange={changeView} />
        <IconAction
          kind="refresh"
          label={t("common.refresh")}
          onClick={() => void load()}
          loading={loading}
        />
        {canWrite ? (
          <>
            <Button
              variant="default"
              leftSection={<UploadIcon />}
              onClick={() => {
                setBundleImportError(null);
                setBundleImportOpen(true);
              }}
            >
              {t("common.import")}
            </Button>
            <Button onClick={openSkillEditorRoute} leftSection={<PlusIcon />}>
              {t("skills.add")}
            </Button>
          </>
        ) : null}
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

      <Text size="sm" c="dimmed">
        {t("skills.intro")}
      </Text>

      {error ? (
        <Alert color="red" title={t("common.loadError")}>
          {error}
        </Alert>
      ) : null}

      <Group gap="sm">
        <Text fw={600}>{t("skills.installed")}</Text>
        <Badge variant="light">{skills.length}</Badge>
      </Group>

      {loading ? (
        <Group justify="center" p="xl">
          <Loader size="sm" />
        </Group>
      ) : visible.length === 0 ? (
        <Text size="sm" c="dimmed">
          {skills.length === 0 ? t("skills.empty") : t("skills.emptyFilter")}
        </Text>
      ) : view === "table" ? (
        <Card withBorder padding={0}>
          <Table.ScrollContainer minWidth={760}>
          <Table striped highlightOnHover withTableBorder verticalSpacing="sm">
            <Table.Thead>
              <Table.Tr>
                <SortableTh
                  field="name"
                  label={t("common.name")}
                  sort={sort}
                  order={order}
                  onSort={onSort}
                />
                <Table.Th>{t("common.slug")}</Table.Th>
                <Table.Th>{t("skills.source")}</Table.Th>
                <Table.Th>{t("common.status")}</Table.Th>
                <SortableTh
                  field="updated"
                  label={t("common.updated")}
                  sort={sort}
                  order={order}
                  onSort={onSort}
                />
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {visible.map((skill) => (
                <Table.Tr key={skill.id ?? skill.slug}>
                  <Table.Td>
                    <Anchor
                      component={Link}
                      to={`/skills/${encodeURIComponent(skill.slug)}`}
                      size="sm"
                    >
                      {skill.name}
                    </Anchor>
                    <Text size="xs" c="dimmed">
                      {skill.description}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Code>{skill.slug}</Code>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {skill.source}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    {canEditSkill(skill) ? (
                      <PublishSwitch
                        published={skill.status === "published"}
                        busy={publishingSlug === skill.slug}
                        onChange={() => void handleToggleSkillPublished(skill)}
                      />
                    ) : (
                      <StatusBadge status={skill.status} />
                    )}
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs">{formatDate(skill.updated_at)}</Text>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={6} justify="flex-end" wrap="nowrap">
                      <IconAction
                        kind="open"
                        label={t("common.open")}
                        onClick={() => void openSkill(skill)}
                      />
                      <IconAction
                        kind="export"
                        label={t("common.export")}
                        loading={exportingSlug === skill.slug}
                        onClick={() => void exportSkill(skill)}
                      />
                      {canEditSkill(skill) ? (
                        <IconAction
                          kind="copy"
                          label={t("common.clone")}
                          onClick={() => void handleCloneSkill(skill)}
                          loading={cloningSlug === skill.slug}
                        />
                      ) : null}
                      {canEditSkill(skill) && skill.source === "manual" ? (
                        <IconAction
                          kind="edit"
                          label={t("common.edit")}
                          onClick={() => openSkillRoute(skill)}
                        />
                      ) : null}
                      {canEditSkill(skill) ? (
                        <IconAction
                          kind="delete"
                          label={t("common.delete")}
                          onClick={() => {
                            setDeleteError(null);
                            setDeleteTarget(skill);
                          }}
                        />
                      ) : null}
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          </Table.ScrollContainer>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, md: 2, xl: 3 }} spacing="md">
          {visible.map((skill) => (
            <Card
              key={skill.id ?? skill.slug}
              withBorder
              style={{ cursor: "pointer" }}
              onClick={() => openSkillRoute(skill)}
            >
              <Stack gap="xs" h="100%">
                <Group justify="space-between" align="flex-start" wrap="nowrap" gap="xs">
                  <Anchor
                    component={Link}
                    to={`/skills/${encodeURIComponent(skill.slug)}`}
                    size="sm"
                    fw={600}
                    lineClamp={2}
                    onClick={(event) => event.stopPropagation()}
                  >
                    {skill.name}
                  </Anchor>
                  <Group gap={4} wrap="nowrap">
                    <Badge size="xs" variant="light" color={skill.source === "skills.sh" ? "blue" : "gray"}>
                      {skill.source}
                    </Badge>
                    {canEditSkill(skill) ? (
                      <PublishSwitch
                        published={skill.status === "published"}
                        busy={publishingSlug === skill.slug}
                        onChange={() => void handleToggleSkillPublished(skill)}
                      />
                    ) : (
                      <StatusBadge status={skill.status} />
                    )}
                  </Group>
                </Group>
                <Code style={{ fontSize: 11 }}>{skill.slug}</Code>
                {skill.description ? (
                  <Text size="xs" c="dimmed" lineClamp={3}>
                    {skill.description}
                  </Text>
                ) : null}
                <Group justify="space-between" mt="auto" align="center">
                  <Text size="xs" c="dimmed">
                    {formatDate(skill.updated_at)}
                  </Text>
                  <Group
                    gap={6}
                    wrap="nowrap"
                    onClick={(event) => event.stopPropagation()}
                    onMouseDown={(event) => event.stopPropagation()}
                  >
                    <IconAction
                      kind="open"
                      label={t("common.open")}
                      onClick={() => void openSkill(skill)}
                    />
                    <IconAction
                      kind="export"
                      label={t("common.export")}
                      loading={exportingSlug === skill.slug}
                      onClick={() => void exportSkill(skill)}
                    />
                    {canEditSkill(skill) ? (
                      <IconAction
                        kind="copy"
                        label={t("common.clone")}
                        onClick={() => void handleCloneSkill(skill)}
                        loading={cloningSlug === skill.slug}
                      />
                    ) : null}
                    {canEditSkill(skill) && skill.source === "manual" ? (
                      <IconAction
                        kind="edit"
                        label={t("common.edit")}
                        onClick={() => openSkillRoute(skill)}
                      />
                    ) : null}
                    {canEditSkill(skill) ? (
                      <IconAction
                        kind="delete"
                        label={t("common.delete")}
                        onClick={() => {
                          setDeleteError(null);
                          setDeleteTarget(skill);
                        }}
                      />
                    ) : null}
                  </Group>
                </Group>
              </Stack>
            </Card>
          ))}
        </SimpleGrid>
      )}

      <EntityImportModal
        opened={bundleImportOpen}
        title={t("common.importTitle")}
        hint={t("common.importHint")}
        busy={bundleImportBusy}
        error={bundleImportError}
        onClose={() => setBundleImportOpen(false)}
        onSubmit={(data) => void importSkillBundle(data)}
      />

      <Modal
        opened={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        title={t("skills.deleteTitle")}
        size="sm"
      >
        <Stack gap="sm">
          <Text size="sm">
            {deleteTarget ? t("skills.deleteBody", { name: deleteTarget.name }) : ""}
          </Text>
          {deleteError ? (
            <Alert color="red" title={t("common.deleteFailed")}>
              {deleteError}
            </Alert>
          ) : null}
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setDeleteTarget(null)}>
              {t("common.cancel")}
            </Button>
            <Button color="red" onClick={() => void handleDelete()} loading={deleting}>
              {t("common.delete")}
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Drawer
        opened={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        position="right"
        size="xl"
        title={detail?.name ?? t("skills.detailTitle")}
      >
        <Stack gap="sm">
          {detailLoading ? (
            <Group justify="center" p="xl">
              <Loader size="sm" />
            </Group>
          ) : null}
          {detailError ? (
            <Alert color="red" title={t("common.loadError")}>
              {detailError}
            </Alert>
          ) : null}
          {detail ? (
            <Stack gap="sm">
              <Group gap="xs">
                <Badge variant="light">{detail.source}</Badge>
                {detail.source_id ? (
                  <Text size="xs" c="dimmed" ff="monospace">
                    {detail.source_id}
                  </Text>
                ) : null}
              </Group>
              {detail.description ? (
                <Text size="sm" c="dimmed">
                  {detail.description}
                </Text>
              ) : null}
              {detail.source_url ? (
                <Anchor href={detail.source_url} target="_blank" rel="noreferrer" size="sm">
                  {detail.source_url}
                </Anchor>
              ) : null}
              <Text fw={600}>{t("skills.content")}</Text>
              <Code block style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>
                {detail.content || t("common.emptyParen")}
              </Code>
              <Text fw={600}>{t("skills.filesCount", { count: detail.files?.length ?? 0 })}</Text>
              {(detail.files ?? []).length === 0 ? (
                <Text size="sm" c="dimmed">
                  {t("skills.noExtraFiles")}
                </Text>
              ) : (
                <Stack gap="sm">
                  {(detail.files ?? []).map((file) => {
                    const body =
                      file.contents ||
                      (file as SkillFile & { content?: string }).content ||
                      t("common.emptyParen");
                    return (
                      <Stack key={file.path} gap={4}>
                        <Text size="xs" fw={600} ff="monospace">
                          {file.path}
                        </Text>
                        <Code block style={{ whiteSpace: "pre-wrap", fontSize: 11 }}>
                          {body}
                        </Code>
                      </Stack>
                    );
                  })}
                </Stack>
              )}
            </Stack>
          ) : null}
        </Stack>
      </Drawer>
    </Stack>
  );
}
