import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Group,
  Loader,
  NumberInput,
  SimpleGrid,
  Stack,
  Text,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { apiFetch, jsonBody } from "../api";
import { PageHeader } from "../components/PageHeader";
import { notifySuccess } from "../notify";
import type { RunLimits } from "../types";

type RunLimitKey =
  | "user_daily_run_limit"
  | "user_daily_token_limit"
  | "max_queued"
  | "max_subruns_per_run"
  | "bootstrap_daily_run_limit"
  | "bootstrap_daily_token_limit";

const RUN_LIMIT_KEYS: RunLimitKey[] = [
  "user_daily_run_limit",
  "user_daily_token_limit",
  "max_queued",
  "max_subruns_per_run",
  "bootstrap_daily_run_limit",
  "bootstrap_daily_token_limit",
];

const EMPTY_INPUTS: Record<RunLimitKey, number | string> = {
  user_daily_run_limit: "",
  user_daily_token_limit: "",
  max_queued: "",
  max_subruns_per_run: "",
  bootstrap_daily_run_limit: "",
  bootstrap_daily_token_limit: "",
};

const inputsFrom = (next: RunLimits): Record<RunLimitKey, number | string> => {
  const out = { ...EMPTY_INPUTS };
  for (const key of RUN_LIMIT_KEYS) out[key] = next[key] ?? "";
  return out;
};

export function LimitsPage() {
  const { t } = useTranslation();
  const [limits, setLimits] = useState<RunLimits | null>(null);
  const [inputs, setInputs] = useState<Record<RunLimitKey, number | string>>(
    EMPTY_INPUTS,
  );
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await apiFetch<RunLimits>("/v1/settings/run-limits");
      setLimits(next);
      setInputs(inputsFrom(next));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const body: Record<RunLimitKey, number | null> = {
        user_daily_run_limit: null,
        user_daily_token_limit: null,
        max_queued: null,
        max_subruns_per_run: null,
        bootstrap_daily_run_limit: null,
        bootstrap_daily_token_limit: null,
      };
      for (const key of RUN_LIMIT_KEYS) {
        const value = inputs[key];
        body[key] = value === "" ? null : Number(value);
      }
      const next = await apiFetch<RunLimits>("/v1/settings/run-limits", {
        method: "PUT",
        body: jsonBody(body),
      });
      setLimits(next);
      setInputs(inputsFrom(next));
      notifySuccess(t("runLimits.saved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Stack gap="md">
      <PageHeader title={t("runLimits.title")} />
      <Text c="dimmed">{t("runLimits.hint")}</Text>
      {error ? <Alert color="red">{error}</Alert> : null}
      {loading ? (
        <Loader size="sm" />
      ) : (
        <Card withBorder padding="lg" radius="md">
          <Stack gap="md">
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <NumberInput
                min={0}
                max={1_000_000}
                allowDecimal={false}
                label={t("runLimits.dailyRuns")}
                placeholder={t("runLimits.inherit", {
                  value: limits?.env_user_daily_run_limit ?? "—",
                })}
                value={inputs.user_daily_run_limit}
                onChange={(value) =>
                  setInputs((prev) => ({ ...prev, user_daily_run_limit: value }))
                }
              />
              <NumberInput
                min={0}
                max={1_000_000_000}
                allowDecimal={false}
                label={t("runLimits.dailyTokens")}
                placeholder={t("runLimits.inherit", {
                  value: limits?.env_user_daily_token_limit ?? "—",
                })}
                value={inputs.user_daily_token_limit}
                onChange={(value) =>
                  setInputs((prev) => ({
                    ...prev,
                    user_daily_token_limit: value,
                  }))
                }
              />
              <NumberInput
                min={1}
                max={100_000}
                allowDecimal={false}
                label={t("runLimits.maxQueued")}
                placeholder={t("runLimits.inherit", {
                  value: limits?.env_max_queued ?? "—",
                })}
                value={inputs.max_queued}
                onChange={(value) =>
                  setInputs((prev) => ({ ...prev, max_queued: value }))
                }
              />
              <NumberInput
                min={1}
                max={1000}
                allowDecimal={false}
                label={t("runLimits.subruns")}
                placeholder={t("runLimits.inherit", {
                  value: limits?.env_max_subruns_per_run ?? "—",
                })}
                value={inputs.max_subruns_per_run}
                onChange={(value) =>
                  setInputs((prev) => ({ ...prev, max_subruns_per_run: value }))
                }
              />
              <NumberInput
                min={0}
                max={1_000_000}
                allowDecimal={false}
                label={t("runLimits.bootstrapRuns")}
                placeholder={t("runLimits.inherit", {
                  value: limits?.env_bootstrap_daily_run_limit ?? "—",
                })}
                value={inputs.bootstrap_daily_run_limit}
                onChange={(value) =>
                  setInputs((prev) => ({
                    ...prev,
                    bootstrap_daily_run_limit: value,
                  }))
                }
              />
              <NumberInput
                min={0}
                max={1_000_000_000}
                allowDecimal={false}
                label={t("runLimits.bootstrapTokens")}
                placeholder={t("runLimits.inherit", {
                  value: limits?.env_bootstrap_daily_token_limit ?? "—",
                })}
                value={inputs.bootstrap_daily_token_limit}
                onChange={(value) =>
                  setInputs((prev) => ({
                    ...prev,
                    bootstrap_daily_token_limit: value,
                  }))
                }
              />
            </SimpleGrid>
            <Group>
              <Button onClick={() => void save()} loading={busy}>
                {t("common.save")}
              </Button>
            </Group>
            {limits ? (
              <Text size="xs" c="dimmed">
                {t("runLimits.effective", {
                  runs: limits.effective_user_daily_run_limit,
                  tokens: limits.effective_user_daily_token_limit,
                  queued: limits.effective_max_queued,
                  subruns: limits.effective_max_subruns_per_run,
                  bootstrapRuns: limits.effective_bootstrap_daily_run_limit,
                  bootstrapTokens: limits.effective_bootstrap_daily_token_limit,
                })}
              </Text>
            ) : null}
            <Text size="xs" c="dimmed">
              {t("runLimits.envHint", {
                runs: limits?.env_user_daily_run_limit ?? "—",
                tokens: limits?.env_user_daily_token_limit ?? "—",
                queued: limits?.env_max_queued ?? "—",
                subruns: limits?.env_max_subruns_per_run ?? "—",
                bootstrapRuns: limits?.env_bootstrap_daily_run_limit ?? "—",
                bootstrapTokens: limits?.env_bootstrap_daily_token_limit ?? "—",
              })}
            </Text>
            <Text size="xs" c="dimmed">
              {t("runLimits.note")}
            </Text>
          </Stack>
        </Card>
      )}
    </Stack>
  );
}
