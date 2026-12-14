/** Общие поля лимитов сервисного ключа и MCP-сервера: черновик ⇄ API ⇄ подписи. */

export type KeyLimits = {
  daily_runs: number | null;
  daily_tokens: number | null;
  runs_per_minute: number | null;
  max_concurrent: number | null;
  expires_at: string | null;
  limits_note: string | null;
};

export type KeyLimitsDraft = {
  daily_runs: number | string;
  daily_tokens: number | string;
  runs_per_minute: number | string;
  max_concurrent: number | string;
  /** Дата последнего дня действия ключа (YYYY-MM-DD), пусто — бессрочно. */
  expires_at: string;
  limits_note: string;
};

export type KeyLimitsBody = {
  daily_runs: number | null;
  daily_tokens: number | null;
  runs_per_minute: number | null;
  max_concurrent: number | null;
  expires_at: string | null;
  limits_note: string | null;
};

export const EMPTY_KEY_LIMITS: KeyLimitsDraft = {
  daily_runs: "",
  daily_tokens: "",
  runs_per_minute: "",
  max_concurrent: "",
  expires_at: "",
  limits_note: "",
};

function numeric(value: number | string): number | null {
  if (value === "" || value === null) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/** Дата → последний момент суток: ключ действует весь указанный день. */
function expiryInstant(day: string): string | null {
  const trimmed = day.trim();
  if (!trimmed) return null;
  const [year, month, date] = trimmed.split("-").map(Number);
  if (!year || !month || !date) return null;
  return new Date(Date.UTC(year, month - 1, date + 1)).toISOString();
}

function dayOf(instant: string | null): string {
  if (!instant) return "";
  const parsed = new Date(instant);
  if (Number.isNaN(parsed.getTime())) return "";
  // Один день назад: дата истечения хранится как начало следующих суток UTC.
  const lastDay = new Date(parsed.getTime() - 60_000);
  return lastDay.toISOString().slice(0, 10);
}

export function keyLimitsFrom(row: KeyLimits): KeyLimitsDraft {
  return {
    daily_runs: row.daily_runs ?? "",
    daily_tokens: row.daily_tokens ?? "",
    runs_per_minute: row.runs_per_minute ?? "",
    max_concurrent: row.max_concurrent ?? "",
    expires_at: dayOf(row.expires_at),
    limits_note: row.limits_note ?? "",
  };
}

export function keyLimitsBody(draft: KeyLimitsDraft): KeyLimitsBody {
  return {
    daily_runs: numeric(draft.daily_runs),
    daily_tokens: numeric(draft.daily_tokens),
    runs_per_minute: numeric(draft.runs_per_minute),
    max_concurrent: numeric(draft.max_concurrent),
    expires_at: expiryInstant(draft.expires_at),
    limits_note: draft.limits_note.trim() || null,
  };
}

/** Части строки «50/сутки · 60 RPM · 2 парал.»; пустой список → ∞. */
export function limitParts(row: KeyLimits): string[] {
  const parts: string[] = [];
  if (row.daily_runs) parts.push(`${row.daily_runs}/day`);
  if (row.daily_tokens) parts.push(`${row.daily_tokens} tokens/day`);
  if (row.runs_per_minute) parts.push(`${row.runs_per_minute} RPM`);
  if (row.max_concurrent) parts.push(`${row.max_concurrent} parallel`);
  return parts;
}

export type ExpiryState = {
  expired: boolean;
  daysLeft: number | null;
};

export function expiryState(instant: string | null): ExpiryState {
  if (!instant) return { expired: false, daysLeft: null };
  const parsed = new Date(instant);
  if (Number.isNaN(parsed.getTime())) return { expired: false, daysLeft: null };
  const msLeft = parsed.getTime() - Date.now();
  return {
    expired: msLeft <= 0,
    daysLeft: Math.ceil(msLeft / 86_400_000),
  };
}
