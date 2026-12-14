import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  PasswordInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { apiFetch, errorMessage, jsonBody } from "../api";
import { PageBreadcrumbs } from "../components/PageBreadcrumbs";
import { useSession } from "../components/AppLayout";
import { notifySuccess } from "../notify";
import type { EmbeddingProvider, EmbeddingProvidersState, EmbeddingTestResult } from "../types";

type Draft = {
  name: string;
  base_url: string;
  model: string;
  api_key: string;
  auth_type: "bearer" | "header" | "none";
  auth_header: string;
  auth_prefix: string;
};

const EMPTY: Draft = {
  name: "",
  base_url: "",
  model: "",
  api_key: "",
  auth_type: "bearer",
  auth_header: "Authorization",
  auth_prefix: "Bearer ",
};

export function EmbeddingProviderEditorPage() {
  const { t } = useTranslation();
  const me = useSession();
  const navigate = useNavigate();
  const { id } = useParams<{ id: string }>();
  const isNew = !id || id === "new";
  const canEdit = me.user.is_superadmin;
  const [state, setState] = useState<EmbeddingProvidersState | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [models, setModels] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [modelsBusy, setModelsBusy] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<EmbeddingTestResult | null>(null);
  const provider = isNew ? null : state?.items.find((item) => item.id === id) ?? null;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const next = await apiFetch<EmbeddingProvidersState>("/v1/settings/embeddings/providers");
      setState(next);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!provider) return;
    setDraft({
      name: provider.name,
      base_url: provider.base_url,
      model: provider.model,
      api_key: "",
      auth_type: provider.auth_type,
      auth_header: provider.auth_header,
      auth_prefix: provider.auth_prefix,
    });
  }, [provider?.id, provider?.updated_at]);

  const loadModels = useCallback(async () => {
    setModelsBusy(true);
    setError(null);
    try {
      const result = await apiFetch<{ models: string[] }>("/v1/settings/embeddings/models", {
        method: "POST",
        body: jsonBody({
          ...(provider ? { provider_id: provider.id } : {}),
          base_url: draft.base_url.trim(),
          model: draft.model,
          auth_type: draft.auth_type,
          auth_header: draft.auth_header,
          auth_prefix: draft.auth_prefix,
          ...(draft.api_key ? { api_key: draft.api_key } : {}),
        }),
      });
      const currentModel = draft.model || provider?.model || "";
      const next = currentModel && !result.models.includes(currentModel)
        ? [currentModel, ...result.models]
        : result.models;
      setModels(next);
      if (!currentModel && next.length > 0) {
        setDraft((prev) => ({ ...prev, model: next[0] }));
      }
    } catch (err) {
      setError(errorMessage(err));
      setModels(draft.model ? [draft.model] : []);
    } finally {
      setModelsBusy(false);
    }
  }, [draft.auth_header, draft.auth_prefix, draft.api_key, draft.auth_type, draft.base_url, draft.model, provider]);

  useEffect(() => {
    if (provider) {
      void loadModels();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider?.id]);

  const save = async () => {
    if (!draft.name.trim() || !draft.base_url.trim() || !draft.model.trim()) {
      setError(t("common.requiredFields"));
      return;
    }
    setBusy("save");
    try {
      const payload = {
        name: draft.name.trim(),
        base_url: draft.base_url.trim(),
        model: draft.model.trim(),
        auth_type: draft.auth_type,
        auth_header: draft.auth_header,
        auth_prefix: draft.auth_prefix,
        ...(draft.api_key ? { api_key: draft.api_key } : {}),
      };
      if (provider) {
        await apiFetch(`/v1/settings/embeddings/providers/${provider.id}`, {
          method: "PATCH",
          body: jsonBody(payload),
        });
      } else {
        const created = await apiFetch<EmbeddingProvider>("/v1/settings/embeddings/providers", {
          method: "POST",
          body: jsonBody(payload),
        });
        navigate(`/admin/embeddings/${created.id}`, { replace: true });
        return;
      }
      notifySuccess(t("embeddings.saved"));
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const test = async () => {
    setBusy("test");
    try {
      setTestResult(
        await apiFetch<EmbeddingTestResult>("/v1/settings/embeddings/test", {
          method: "POST",
          body: jsonBody({
            ...(provider ? { provider_id: provider.id } : {}),
            base_url: draft.base_url.trim(),
            model: draft.model.trim(),
            auth_type: draft.auth_type,
            auth_header: draft.auth_header,
            auth_prefix: draft.auth_prefix,
            ...(draft.api_key ? { api_key: draft.api_key } : {}),
          }),
        }),
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  if (!canEdit) {
    return <Alert color="gray" title={t("common.viewOnly")}>{t("llmSettings.viewOnlyBody")}</Alert>;
  }
  if (loading) {
    return <Group justify="center" py="xl"><Loader /></Group>;
  }
  if (!isNew && !provider) {
    return <Alert color="yellow" title={t("embeddings.notFound")}>{error}</Alert>;
  }

  return (
    <Stack gap="md">
      <PageBreadcrumbs
        items={[
          { label: t("embeddings.title"), to: "/admin/embeddings" },
          { label: isNew ? t("embeddings.newTitle") : provider?.name ?? id ?? "" },
        ]}
      />
      <Group justify="space-between">
        <Text fw={700} size="xl">
          {isNew ? t("embeddings.newTitle") : provider?.name}
        </Text>
        <Button variant="default" onClick={() => navigate("/admin/embeddings")}>
          {t("common.backToList")}
        </Button>
      </Group>
      {error ? <Alert color="red" title={t("common.error")}>{error}</Alert> : null}
      <Card withBorder>
        <Stack gap="sm">
          <TextInput label={t("common.name")} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.currentTarget.value })} required />
          <TextInput label="base_url" value={draft.base_url} onChange={(event) => setDraft({ ...draft, base_url: event.currentTarget.value })} required />
          <Group align="flex-end">
            <Select
              style={{ flex: 1 }}
              label="model"
              data={models.map((model) => ({ value: model, label: model }))}
              value={draft.model || null}
              onChange={(value) => setDraft({ ...draft, model: value ?? "" })}
              searchable
              allowDeselect={false}
              placeholder={modelsBusy ? t("agentEditor.modelsLoading") : t("embeddings.modelPlaceholder")}
              disabled={modelsBusy}
            />
            <Button variant="light" onClick={() => void loadModels()} loading={modelsBusy}>
              {t("embeddings.fetchModels")}
            </Button>
          </Group>
          <PasswordInput
            label={t("llmSettings.apiKey")}
            description={provider ? t("llmSettings.apiKeyKeepHint") : t("llmSettings.apiKeyHintLocal")}
            value={draft.api_key}
            onChange={(event) => setDraft({ ...draft, api_key: event.currentTarget.value })}
          />
          <Select
            label={t("llmSettings.auth")}
            data={[
              { value: "bearer", label: t("llmSettings.authTypes.bearer.label") },
              { value: "header", label: t("llmSettings.authTypes.custom.label") },
              { value: "none", label: t("llmSettings.authTypes.none.label") },
            ]}
            value={draft.auth_type}
            onChange={(value) => setDraft({ ...draft, auth_type: (value as Draft["auth_type"] | null) ?? "bearer" })}
            allowDeselect={false}
          />
          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput label={t("llmSettings.authHeader")} value={draft.auth_header} onChange={(event) => setDraft({ ...draft, auth_header: event.currentTarget.value })} />
            <TextInput label={t("llmSettings.authPrefix")} value={draft.auth_prefix} onChange={(event) => setDraft({ ...draft, auth_prefix: event.currentTarget.value })} />
          </SimpleGrid>
          {testResult ? <Alert color="green">{t("embeddings.testOk", { dimensions: testResult.dimensions })}</Alert> : null}
          <Group justify="flex-end">
            <Button variant="light" onClick={() => void test()} loading={busy === "test"}>
              {t("embeddings.test")}
            </Button>
            <Button onClick={() => void save()} loading={busy === "save"}>
              {t("common.save")}
            </Button>
          </Group>
        </Stack>
      </Card>
    </Stack>
  );
}
