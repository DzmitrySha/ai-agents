# Идеи на будущее расширение

Черновик продуктовых/технических идей. **Не контракт** и не обязательный roadmap —
ориентир, чтобы не плодить сущности «потому что так в Cursor».

Текущий канон: [`GUIDE-AGENTS-SKILLS-TOOLS.md`](GUIDE-AGENTS-SKILLS-TOOLS.md),
[`GUIDE-EXTERNAL-API.md`](GUIDE-EXTERNAL-API.md), [`API.md`](API.md),
[`CONTEXT-ROADMAP.md`](CONTEXT-ROADMAP.md).

---

## 1. Что уже есть (базовая модель)

| Сущность | Роль |
|----------|------|
| **Agent** | `system_prompt` + tools + skills + LLM/limits; запуск через `/v1/runs` / MCP |
| **Tool** | действие (builtin / HTTP / `mcp:…`) |
| **Skill** | текст `SKILL.md`; при run — **индекс** в prompt + `load_skill(slug)` |

Оркестрация: фабрика и клиенты зовут агентов снаружи; **внутри** run — субагенты `call_agent` (depth=1 по умолчанию).

---

## 2. Не зеркалить весь каталог Cursor

(без изменений — см. предыдущую редакцию §2)

| Cursor | Смысл | У нас сейчас / вывод |
|--------|--------|----------------------|
| **Rules** | конвенции | `system_prompt` + skills |
| **Subagents** | делегирование | `sub_agents` + `call_agent` (MVP) |
| **MCPs** | внешние tools | connections + `mcp_meta` при большом каталоге |

Отдельный каталог Rules — **не добавлять** (тип skill / тег при необходимости).

---

## 3. Ленивые skills — **реализовано (index)**

Индекс slug + description; полное тело через `load_skill`. В harness: `skills_mode: "index"`.

Опционально `skills_mode: always` — только по явному запросу бизнеса (legacy).

---

## 4. Субагенты — **реализовано (MVP)**

`sub_agents`, `call_agent`, child `run_id`, дерево в UI, лимиты depth/count.

Дозакрыто: cancel cascade на детей; структурированный ответ `call_agent` (`child_run_id`, `status`, `summary`).

Не в MVP: depth > 1, полный стрим мыслей ребёнка в родителя.

---

## 5. Commands / Hooks (низкий приоритет)

Без CRUD «как Cursor», пока нет боли. Webhooks платформы — см. §7 фаза 5.

---

## 6. Порядок внедрения (актуальный)

1. ~~Ленивые skills~~ — готово.
2. ~~Субагенты depth=1~~ — готово.
3. **Context budgeting** — split tool results, `read_run_fragment`, `preserve_tool_pairs`.
4. **MCP meta** (`tools_binding_mode: mcp_meta`) — progressive disclosure (идея Code Mode).
5. **`run_plan`** (JSON DSL) — code-as-plan под feature-flag.
6. По нагрузке: depth > 1, `run_artifacts`, webhooks, LLM-summarize истории.

---

## 7. Context budgeting (прогрессивно, без Cloudflare Workers)

**Проблема:** глобальный `tool_output_max_chars` и `trim_messages` отбрасывают данные из контекста модели — важное можно потерять, если нет полной копии.

**Слои:**

| Слой | Назначение |
|------|------------|
| Полный след | `tool.result.output` в `run_events` (лимит `RUN_EVENT_PAYLOAD_MAX_CHARS`) |
| Модель | preview + подсказка `read_run_fragment` |
| Сжатие на источнике | HTTP `transform`/RAG, MCP meta, субагенты |

**Режимы агента** (в `limits` snapshot):

- `context_policy`: `last` \| `preserve_tool_pairs`
- `tools_binding_mode`: `direct` \| `mcp_meta` (авто при ≥ `MCP_META_TOOLS_THRESHOLD`)
- `subrun_return_mode`: `output` \| `summary_only`
- `plan_enabled`: bool + env `RUN_PLAN_ENABLED`

Понятное описание — [`GUIDE-CONTEXT-RUN.md`](GUIDE-CONTEXT-RUN.md); контракт — [`API.md`](API.md).