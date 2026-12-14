"""Fix get-heat-losses: period params without Python-reserved names.

``from`` is a Python keyword. A Pydantic model with that field loses it from
``__init__`` and LangChain silently drops it from the tool schema shown to the
LLM. The tool now exposes ``period_from`` / ``period_to`` and maps them to the
upstream API's ``from`` / ``to`` query parameters.

The migration is idempotent and only touches the known demo tool/agent.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "034_fix_heat_losses_params"
down_revision: str | None = "033_tool_last_test"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOOL_SLUG = "get-heat-losses"
AGENT_SLUG = "te-losses-analyzer"

TOOL_HEADER = """\
Потери в теплосетях (компания). Запрашивает данные о потерях по кампаниям за период через GET https://losses.example.com/api/public/campaigns.

Параметры:
- period_from — начало периода включительно. Формат M.YYYY (например, 1.2026). Обязателен.
- period_to — конец периода включительно, не раньше period_from. Формат M.YYYY (например, 12.2026). Обязателен.
- orgCode — код организации из справочника ниже. Необязателен: без него вернутся все организации.
- scenario — fact (фактические, по умолчанию) или norm (нормативные).
- children — true (вернуть вложенное поддерево) или false (сводный узел, по умолчанию).

Правило периода: если пользователь назвал только год — period_from=1.<год>, period_to=12.<год>. Если назвал только месяц — period_from=period_to=<месяц>.<год>. Если период не назван — уточни начало и конец.

"""

PROMPT = """\
Агент «Потери в теплосетях» (компания).

Данные получай только через инструмент get-heat-losses. Не выдумывай значения.

Параметры:
- period_from — начало периода включительно, формат M.YYYY (например, 1.2026). Обязателен.
- period_to — конец периода включительно, формат M.YYYY (например, 12.2026). Обязателен, не раньше period_from.
- orgCode — код организации из справочника в описании инструмента. Если организация не названа и пользователь не сказал «все» — задай один уточняющий вопрос.
- scenario — fact (факт) или norm (норматив). Если не назван — fact; передавай явно.
- children — true (с подчинёнными) или false. Если не назван — false.

Правила периода:
- «за 2026», «2026 год» → period_from=1.2026, period_to=12.2026.
- «текущий год» → period_from=1.<текущий год>, period_to=<текущий месяц>.<текущий год>.
- «прошлый год» → period_from=1.<год−1>, period_to=12.<год−1>.
- «январь 2025» → 1.2025 … 1.2025.
- «лето 2025» → 6.2025 … 8.2025; «осень 2025» → 9.2025 … 11.2025; «лето-осень 2025» → 6.2025 … 11.2025.
- Если период не указан вообще — задай один уточняющий вопрос.
- Если период больше 36 месяцев — разбей на несколько вызовов по годам.

Порядок:
1. Извлеки параметры из запроса.
2. Если orgCode не назван и не сказано «все» — задай один вопрос и не вызывай инструмент.
3. Вызови get-heat-losses. period_from и period_to передавай всегда вместе.
4. Ответ: сначала блок «Параметры запроса» (период, сценарий, организация, children), затем данные из ответа инструмента. null — «нет данных».
5. Ошибку инструмента объясни кратко, без пересказа справочника.

Запреты:
- Не вызывай инструмент без period_from или period_to.
- Не подставляй orgCode, если организация не названа.
- Не выдумывай данные.
"""


def _load(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _rename_params(params: list[dict[str, Any]]) -> bool:
    changed = False
    for param in params:
        name = param.get("name")
        if name == "from":
            param["name"] = "period_from"
            changed = True
        elif name == "to":
            param["name"] = "period_to"
            changed = True

        if param.get("name") == "period_from":
            param["description"] = (
                "Начало периода включительно. Формат M.YYYY (например, 1.2026). "
                "Обязателен."
            )
        elif param.get("name") == "period_to":
            param["description"] = (
                "Конец периода включительно, не раньше period_from. "
                "Формат M.YYYY (например, 12.2026). Обязателен."
            )
    return changed


def _rename_query(query: dict[str, Any]) -> bool:
    changed = False
    for key, value in list(query.items()):
        if not isinstance(value, str):
            continue
        rendered = value.replace("{from}", "{period_from}").replace(
            "{to}", "{period_to}"
        )
        if rendered != value:
            query[key] = rendered
            changed = True
    return changed


def _tool_description(existing: str) -> str:
    marker = "### Справочник организаций"
    tail = existing[existing.find(marker) :] if marker in existing else ""
    return TOOL_HEADER + tail


def upgrade() -> None:
    bind = op.get_bind()
    tool = (
        bind.execute(
            sa.text(
                "select id, description, query, parameters "
                "from custom_tools where slug = :slug"
            ),
            {"slug": TOOL_SLUG},
        )
        .mappings()
        .first()
    )

    params: list[dict[str, Any]] = []
    query: dict[str, Any] = {}
    description = ""

    if tool is not None:
        params = _load(tool["parameters"]) or []
        query = _load(tool["query"]) or {}
        old_description = str(tool["description"] or "")
        if (
            "period_from" not in old_description
            or "from и to обязательны" in old_description
        ):
            description = _tool_description(old_description)
        else:
            description = old_description
        params_changed = _rename_params(params)
        query_changed = _rename_query(query)
        if params_changed or query_changed or description != tool["description"]:
            bind.execute(
                sa.text(
                    "update custom_tools "
                    "set parameters = cast(:params as json), "
                    "    query = cast(:query as json), "
                    "    description = :description, "
                    "    updated_at = now() "
                    "where slug = :slug"
                ),
                {
                    "params": _dump(params),
                    "query": _dump(query),
                    "description": description,
                    "slug": TOOL_SLUG,
                },
            )

    agent = (
        bind.execute(
            sa.text(
                "select id, system_prompt, published_version_id "
                "from agents where slug = :slug"
            ),
            {"slug": AGENT_SLUG},
        )
        .mappings()
        .first()
    )
    if agent is None or tool is None:
        return

    if agent["published_version_id"] is None:
        # Draft agent: update the editor only, do not publish it.
        draft_prompt = str(agent["system_prompt"] or "")
        if "period_from" not in draft_prompt or "get-te-losses-ve" in draft_prompt:
            bind.execute(
                sa.text(
                    "update agents set system_prompt = :prompt, updated_at = now() "
                    "where id = :agent_id"
                ),
                {"prompt": PROMPT, "agent_id": agent["id"]},
            )
        return

    latest = (
        bind.execute(
            sa.text(
                "select id, version, snapshot, created_by "
                "from agent_versions where id = :version_id"
            ),
            {"version_id": agent["published_version_id"]},
        )
        .mappings()
        .first()
    )
    if latest is None:
        return

    snapshot = _load(latest["snapshot"]) or {}
    snapshot_prompt = str(snapshot.get("system_prompt") or "")
    if "period_from" in snapshot_prompt and "get-te-losses-ve" not in snapshot_prompt:
        return

    snapshot["system_prompt"] = PROMPT
    for definition in snapshot.get("tool_defs") or []:
        if definition.get("slug") == TOOL_SLUG:
            definition["parameters"] = params
            definition["query"] = query
            definition["description"] = description

    new_id = str(uuid.uuid4())
    max_version = bind.execute(
        sa.text(
            "select coalesce(max(version), 0) from agent_versions "
            "where agent_id = :agent_id"
        ),
        {"agent_id": agent["id"]},
    ).scalar_one()
    version = int(max_version) + 1
    bind.execute(
        sa.text(
            "insert into agent_versions "
            "(id, agent_id, version, snapshot, created_by) "
            "values (:id, :agent_id, :version, cast(:snapshot as json), :created_by)"
        ),
        {
            "id": new_id,
            "agent_id": agent["id"],
            "version": version,
            "snapshot": _dump(snapshot),
            "created_by": latest["created_by"],
        },
    )
    bind.execute(
        sa.text(
            "update agents "
            "set system_prompt = :prompt, published_version_id = :version_id, "
            "    updated_at = now() "
            "where id = :agent_id"
        ),
        {
            "prompt": PROMPT,
            "version_id": new_id,
            "agent_id": agent["id"],
        },
    )


def downgrade() -> None:
    # Data migration: the old parameter names are intentionally not restored.
    pass
