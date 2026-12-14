/** Редактор лимитов ключа: суточные квоты, RPM, параллельность, срок, заметка. */

import { NumberInput, SimpleGrid, Stack, TextInput } from "@mantine/core";
import { useTranslation } from "react-i18next";
import type { KeyLimitsDraft } from "../keyLimits";

type Props = {
  value: KeyLimitsDraft;
  onChange: (next: KeyLimitsDraft) => void;
  disabled?: boolean;
};

export function KeyLimitsEditor({ value, onChange, disabled = false }: Props) {
  const { t } = useTranslation();
  const set = <K extends keyof KeyLimitsDraft>(
    key: K,
    next: KeyLimitsDraft[K],
  ) => onChange({ ...value, [key]: next });

  return (
    <Stack gap="sm">
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <NumberInput
          size="xs"
          min={0}
          max={1_000_000}
          allowDecimal={false}
          disabled={disabled}
          label={t("keyLimits.dailyRuns")}
          placeholder={t("keyLimits.unlimitedHint")}
          value={value.daily_runs}
          onChange={(next) => set("daily_runs", next)}
        />
        <NumberInput
          size="xs"
          min={0}
          max={1_000_000_000}
          allowDecimal={false}
          disabled={disabled}
          label={t("keyLimits.dailyTokens")}
          placeholder={t("keyLimits.unlimitedHint")}
          value={value.daily_tokens}
          onChange={(next) => set("daily_tokens", next)}
        />
        <NumberInput
          size="xs"
          min={0}
          max={6000}
          allowDecimal={false}
          disabled={disabled}
          label={t("keyLimits.runsPerMinute")}
          placeholder={t("keyLimits.unlimitedHint")}
          value={value.runs_per_minute}
          onChange={(next) => set("runs_per_minute", next)}
        />
        <NumberInput
          size="xs"
          min={0}
          max={1000}
          allowDecimal={false}
          disabled={disabled}
          label={t("keyLimits.maxConcurrent")}
          placeholder={t("keyLimits.unlimitedHint")}
          value={value.max_concurrent}
          onChange={(next) => set("max_concurrent", next)}
        />
        <TextInput
          size="xs"
          type="date"
          disabled={disabled}
          label={t("keyLimits.expiresAt")}
          description={t("keyLimits.expiresHint")}
          value={value.expires_at}
          onChange={(event) => set("expires_at", event.currentTarget.value)}
        />
        <TextInput
          size="xs"
          disabled={disabled}
          maxLength={500}
          label={t("keyLimits.note")}
          placeholder={t("keyLimits.notePlaceholder")}
          value={value.limits_note}
          onChange={(event) => set("limits_note", event.currentTarget.value)}
        />
      </SimpleGrid>
    </Stack>
  );
}
