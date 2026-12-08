from __future__ import annotations

from collections import Counter
from copy import deepcopy
from html import escape, unescape
from html.parser import HTMLParser
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.performance.models import PerformanceReviewQuestion, PerformanceReviewRule
from app.performance.assessment_roles import node_role_code


def _option(value: dict, index: int) -> dict:
    label = str(value.get("label") or value.get("name") or value.get("code") or "")
    return {
        "id": str(value.get("id") or value.get("value") or index),
        "label": label,
        **({"code": value["code"]} if "code" in value else {}),
        **({"name": value["name"]} if "name" in value else {}),
        **({"description": value.get("description", value.get("level_description"))} if "description" in value or "level_description" in value else {}),
        "color": value.get("color"),
        "placeholder": value.get("placeholder") or value.get("content") or value.get("prompt") or "",
        "required": bool(value.get("required", False)),
    }


def _inline_options(content: dict, item: dict | None = None) -> list[dict]:
    if item is not None and "options" in item:
        raw = item.get("options")
    else:
        raw = content.get("options") or content.get("defaultFields") or content.get("default_fields")
    options: list[dict] = []
    seen_ids: set[str] = set()
    for index, value in enumerate(raw or []):
        if not isinstance(value, dict):
            continue
        option = _option(value, index)
        base_id = option["id"]
        option_id = base_id
        suffix = 1
        while option_id in seen_ids:
            option_id = f"{base_id}-{suffix}"
            suffix += 1
        option["id"] = option_id
        seen_ids.add(option_id)
        options.append(option)
    return options


def _item_kind(content: dict, item: dict) -> str:
    return item.get("kind") or ("rating" if content.get("type") == "rating" else "fill")


def _rating_reference(content: dict) -> str:
    items = [item for item in content.get("items") or [] if _item_kind(content, item) == "rating"]
    return str(content.get("ratingOptionId") or ((items[-1].get("ratingOptionId") or items[-1].get("id")) if items else ""))


def review_question_ids(value) -> set[int]:
    if isinstance(value, list):
        return set().union(*(review_question_ids(item) for item in value))
    if not isinstance(value, dict):
        return set()
    references = [value.get("ratingOptionId")]
    if value.get("type") == "rating":
        references.append(_rating_reference(value))
        for item in value.get("items") or []:
            if _item_kind(value, item) == "rating":
                references.append(item.get("ratingOptionId") or item.get("id"))
    elif value.get("kind") == "rating":
        references.append(value.get("ratingOptionId") or value.get("id"))
    return {int(str(reference)) for reference in references if str(reference).isdigit()} | set().union(
        *(review_question_ids(item) for item in value.values())
    )


def _normalize_rating_item(content: dict) -> None:
    if content.get("type") != "rating":
        return
    reference = _rating_reference(content)
    if reference:
        content["ratingOptionId"] = reference


async def hydrate_self_summary_template(template: dict, db: AsyncSession, *, refresh_rating_colors: bool = False) -> dict:
    hydrated = deepcopy(template)
    contents = hydrated.get("content") or []
    for content in contents:
        _normalize_rating_item(content)
    rating_targets = []
    for content in contents:
        if content.get("type") == "prompt":
            continue
        if content.get("type") == "rating":
            rating_targets.append((content, _rating_reference(content)))
        for item in content.get("items") or []:
            if _item_kind(content, item) == "rating":
                reference = str(item.get("ratingOptionId") or item.get("id") or _rating_reference(content))
                if item.get("kind") == "rating":
                    rating_targets.append((item, reference))
    question_ids = {int(reference) for _, reference in rating_targets if reference.isdigit()}
    questions: dict[int, tuple[PerformanceReviewQuestion, PerformanceReviewRule]] = {}
    if question_ids:
        rows = (
            await db.execute(
                select(PerformanceReviewQuestion, PerformanceReviewRule)
                .join(PerformanceReviewRule, PerformanceReviewRule.id == PerformanceReviewQuestion.rule_id)
                .where(PerformanceReviewQuestion.id.in_(question_ids))
            )
        ).all()
        questions = {question.id: (question, rule) for question, rule in rows}

    for target, raw_id in rating_targets:
        pair = questions.get(int(raw_id)) if raw_id.isdigit() else None
        if pair:
            question, rule = pair
            levels = [
                level for level in ((rule.config or {}).get("levels") or [])
                if isinstance(level, dict)
            ]
            if target.get("options") is None:
                target["options"] = [_option(level, index) for index, level in enumerate(levels)]
            else:
                levels_by_id = {
                    str(level["id"]): level for level in levels if level.get("id") is not None
                }
                levels_by_code = {
                    str(level["code"]): level for level in levels if level.get("code") is not None
                }
                options = target["options"]
                if refresh_rating_colors:
                    rule_codes = Counter(str(level["code"]) for level in levels if level.get("code") is not None)
                    template_codes = Counter(str(option["code"]) for option in options if option.get("code") is not None)
                    template_ids = {str(option["id"]) for option in options if option.get("id") is not None}
                for option in options:
                    exact_match = levels_by_id.get(str(option.get("id")))
                    code = str(option["code"]) if option.get("code") is not None else None
                    level = exact_match or levels_by_code.get(code)
                    if not level:
                        continue
                    defaults = _option(level, 0)
                    if refresh_rating_colors:
                        if exact_match or (rule_codes[code] == template_codes[code] == 1 and str(level.get("id")) not in template_ids):
                            if "color" in level:
                                option["color"] = level["color"]
                        else:
                            defaults.pop("color", None)
                    if "level_description" in option and "description" not in option:
                        defaults["description"] = option["level_description"]
                    for key, value in defaults.items():
                        if key not in option:
                            option[key] = value
            if not target.get("ratingDisplayMode"):
                target["ratingDisplayMode"] = question.display_mode or "标签样式"
            if target.get("description") is None:
                target["description"] = question.description or ""
    for content in contents:
        if content.get("type") == "custom" and content.get("questionType") == "tag" and not content.get("options"):
            content["options"] = _inline_options(content)
    return hydrated


def _visible_prompt(prompt: object, *, filling: bool) -> bool:
    return (
        isinstance(prompt, dict)
        and prompt.get("allowView") is not False
        and (filling or prompt.get("onlyWhenFilling") is not True)
    )


def build_self_summary_schema(template: dict, *, include_prompts: bool = False, filling: bool = False) -> list[dict]:
    sections: list[dict] = []
    for content_index, content in enumerate(template.get("content") or []):
        if (content.get("content_slot") or "fill") != "fill":
            continue
        content = deepcopy(content)
        _normalize_rating_item(content)
        section_id = str(content.get("content_id") or content.get("id") or content_index)
        settings = content.get("settings") or {}
        fields: list[dict] = []
        elements: list[dict] = []
        if content.get("type") == "prompt":
            prompt = content.get("prompt")
            if include_prompts and _visible_prompt(prompt, filling=filling):
                elements.append({"kind": "prompt", "id": section_id, "prompt": deepcopy(prompt)})
            if elements:
                sections.append({"id": section_id, "name": "", "description": "", "allow_multiple": False, "fields": [], "elements": elements})
            continue
        seen_field_ids: set[str] = set()
        for item_index, item in enumerate(content.get("items") or []):
            kind = _item_kind(content, item)
            if kind == "prompt":
                prompt = item.get("prompt")
                if include_prompts and _visible_prompt(prompt, filling=filling):
                    elements.append({"kind": "prompt", "id": str(item.get("id") or f"{section_id}-prompt-{item_index}"), "prompt": deepcopy(prompt)})
                continue
            item_settings = item.get("settings") or {}
            if item_settings.get("mode") == "hidden":
                continue
            content_type = content.get("type")
            is_fill = kind == "fill" and (item.get("kind") == "fill" or content_type == "custom")
            question_type = (
                item.get("questionType")
                or content.get("questionType")
                or "text"
            ) if is_fill else None
            field_type = "rating" if kind == "rating" else (
                "tag_with_followup" if is_fill and question_type == "tag" else "rich_text"
            )
            option_content = {} if item.get("kind") == "fill" and content_type == "rating" else content
            options = _inline_options(option_content, item) if field_type in {"rating", "tag_with_followup"} else []
            base_field_id = str(item.get("id") or f"{section_id}-{item_index}")
            field_id = base_field_id
            suffix = 1
            while field_id in seen_field_ids:
                field_id = f"{base_field_id}-{suffix}"
                suffix += 1
            seen_field_ids.add(field_id)
            field = {
                "id": field_id,
                "type": field_type,
                "label": item.get("label") or ("" if (content.get("settings") or {}).get("hideName") else content.get("name")) or "填写题",
                "required": bool(item_settings.get("required", (content.get("settings") or {}).get("required", False))),
                "placeholder": item.get("hint") or "提示",
                "options": options,
            }
            if field_type == "rating":
                field["display_mode"] = item.get("ratingDisplayMode") or content.get("ratingDisplayMode") or "标签样式"
                field["hide_name"] = bool(item_settings.get("hideName", False))
                field["allow_unknown"] = (content.get("settings") or {}).get("allowUnknown") is True
            elif is_fill and question_type == "text":
                field["hide_name"] = bool(item_settings.get("hideName", False))
            elif is_fill and question_type == "tag":
                field["hide_name"] = bool(item_settings.get("hideName", False))
                field["description"] = item.get("hint") or ""
                field["placeholder"] = "请输入补充说明"
                field["hide_description"] = bool(item_settings.get("hideDescription", False))
                field["default_all"] = bool(item.get("defaultAll", content.get("defaultAll", False)))
            if item_settings.get("hideName"):
                field["hide_name"] = True
                field["label"] = ""
            if item_settings.get("hideDescription"):
                field["hide_description"] = True
                field["placeholder"] = ""
                if "description" in field:
                    field["description"] = ""
            if item_settings.get("mode") == "view":
                field["readonly"] = True
                field["required"] = False
                field.pop("description", None)
                if field_type in {"rich_text", "rating"}:
                    field["placeholder"] = ""
            fields.append(field)
            elements.append({"kind": "field", "id": field_id})
        if fields or elements:
            sections.append({
                "id": section_id,
                "name": "" if settings.get("hideName") else content.get("name") or "填写内容",
                "description": "" if settings.get("hideDescription") else content.get("description") or "",
                "allow_multiple": bool(settings.get("allowMultiple", False)),
                "fields": fields,
                **({"elements": elements} if include_prompts else {}),
            })
    return sections


def _content_identity(content: dict) -> str:
    return str(content.get("content_id") or content.get("id") or "")


def _task_attribute(task: object, name: str, default: object = None) -> object:
    if isinstance(task, dict):
        return task.get(name, default)
    return getattr(task, name, default)


def _view_override_item(content: dict, field_id: str) -> dict | None:
    return next(
        (item for item in content.get("items") or [] if str(item.get("id") or "") == field_id),
        None,
    )


def _view_bool_setting(view_item: dict | None, source_item: dict | None, key: str, default: bool = False) -> bool:
    for item in (view_item, source_item):
        settings = item.get("settings") if isinstance(item, dict) else None
        if isinstance(settings, dict) and key in settings:
            return bool(settings[key])
    return default


def _project_result_view_schema(final_template: dict, view_contents: list[dict]) -> list[dict]:
    final_by_id = {
        _content_identity(content): content for content in final_template.get("content") or []
        if isinstance(content, dict) and (content.get("content_slot") or "fill") == "fill"
    }
    source_contents = []
    for view in view_contents:
        source = final_by_id.get(_content_identity(view))
        if view.get("type") == "prompt":
            source = view
        if source is not None:
            source_contents.append({**deepcopy(source), "content_slot": "fill"})
    view_by_id = {_content_identity(content): content for content in view_contents}
    for content in source_contents:
        view = view_by_id[_content_identity(content)]
        content["settings"] = {**(content.get("settings") or {}), **(view.get("settings") or {})}
        if content.get("type") == "prompt":
            prompt = content.get("prompt") or {}
            content["prompt"] = {**prompt, **{key: view["prompt"][key] for key in ("allowView", "onlyWhenFilling") if key in (view.get("prompt") or {})}, **{key: view["settings"][key] for key in ("allowView",) if key in (view.get("settings") or {})}}
        remaining_items = list(content.get("items") or [])
        ordered_items = []
        for local_item in view.get("items") or []:
            source_item = next((item for item in remaining_items if str(item.get("id") or "") == str(local_item.get("id") or "")), None)
            if source_item is not None:
                ordered_items.append(source_item)
                remaining_items.remove(source_item)
            elif local_item.get("kind") == "prompt":
                ordered_items.append(deepcopy(local_item))
        content["items"] = ordered_items + remaining_items
        for item in content.get("items") or []:
            override = _view_override_item(view, str(item.get("id") or ""))
            source_settings = item.get("settings") or {}
            override_settings = (override or {}).get("settings") or {}
            item["settings"] = {
                **source_settings,
                **{key: override_settings[key] for key in ("allowView", "hideName", "hideDescription") if key in override_settings},
            }
            if item.get("kind") == "prompt":
                item["prompt"] = {
                    **(item.get("prompt") or {}),
                    **{key: override["prompt"][key] for key in ("allowView", "onlyWhenFilling") if key in ((override or {}).get("prompt") or {})},
                    **{key: override_settings[key] for key in ("allowView", "onlyWhenFilling") if key in override_settings},
                }
            if override_settings.get("mode") == "hidden":
                item["settings"]["mode"] = "hidden"
    source_by_id = {_content_identity(content): content for content in source_contents}
    source_schema = build_self_summary_schema({"content": source_contents}, include_prompts=True)
    projected: list[dict] = []
    for section in source_schema:
        content_id = str(section.get("id") or "")
        source = source_by_id.get(content_id)
        view = view_by_id.get(content_id)
        if source is None:
            continue
        source_settings = source.get("settings") or {}
        view_settings = (view or {}).get("settings") or {}
        if source_settings.get("allowView") is False:
            continue
        hide_name = bool(view_settings.get("hideName", source_settings.get("hideName", False)))
        hide_description = bool(view_settings.get("hideDescription", source_settings.get("hideDescription", False)))
        section["hide_name"] = hide_name
        section["hide_description"] = hide_description
        if hide_name:
            section["name"] = ""
        if hide_description:
            section["description"] = ""
        source_items = {
            str(item.get("id") or ""): item
            for item in source.get("items") or []
            if isinstance(item, dict)
        }
        fields = []
        for field in section.get("fields") or []:
            if field.get("type") not in {"rich_text", "tag_with_followup", "rating"}:
                continue
            source_item = source_items.get(field["id"])
            view_item = _view_override_item(view or {}, field["id"]) if view else None
            if not _view_bool_setting(view_item, source_item, "allowView", True):
                continue
            field = deepcopy(field)
            field_hide_name = _view_bool_setting(view_item, source_item, "hideName", field.get("hide_name", False))
            field_hide_description = _view_bool_setting(view_item, source_item, "hideDescription", field.get("hide_description", False))
            field["hide_name"] = field_hide_name
            field.pop("description", None)
            if field.get("type") in {"rich_text", "rating"}:
                field["placeholder"] = ""
            if field.get("type") == "tag_with_followup":
                field["hide_description"] = field_hide_description
            if field_hide_name:
                field["label"] = ""
            if field_hide_description:
                field["placeholder"] = ""
            fields.append(field)
        section["fields"] = fields
        field_ids = {field["id"] for field in fields}
        section["elements"] = [
            element for element in section.get("elements") or []
            if element["kind"] == "prompt" or element["id"] in field_ids
        ]
        if fields or section["elements"]:
            projected.append(section)
    return projected


def project_reference_content(source_template: dict, relation: dict, answers: dict) -> tuple[list[dict], dict]:
    if (relation.get("settings") or {}).get("allowView") is False:
        return [], {}
    content_settings = ((relation.get("reference_settings") or {}).get("content_settings") or {})
    source_contents = [
        content for content in source_template.get("content") or []
        if isinstance(content, dict) and (content.get("content_slot") or "fill") == "fill"
    ]
    view_contents = []
    for source in source_contents:
        content_id = _content_identity(source)
        override = content_settings.get(content_id) or {}
        if not isinstance(override, dict):
            override = {}
        view = {**deepcopy(source), "content_slot": "view", "settings": {**(source.get("settings") or {}), **(override.get("root") or {})}}
        items_by_id = override.get("items") or {}
        view["items"] = [
            {**deepcopy(item), "settings": {**(item.get("settings") or {}), **items_by_id.get(str(item.get("id") or ""), {})}}
            for item in source.get("items") or []
        ]
        if source.get("type") == "prompt":
            view["prompt"] = {**(source.get("prompt") or {}), **(override.get("root") or {})}
        for item in view["items"]:
            if item.get("kind") == "prompt":
                local = items_by_id.get(str(item.get("id") or ""), {})
                item["prompt"] = {**(item.get("prompt") or {}), **{key: local[key] for key in ("allowView", "onlyWhenFilling") if key in local}}
        view_contents.append(view)
    schema = _project_result_view_schema({"content": source_contents}, view_contents)
    return schema, project_self_summary_answers(schema, answers, include_readonly=True)


def _rating_answer_empty(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def rating_answer_is_unknown(value: object) -> bool:
    if isinstance(value, list):
        value = next((item for item in value if not _rating_answer_empty(item)), None)
    candidates = (value.get(key) for key in ("option_id", "id", "value")) if isinstance(value, dict) else (value,)
    return any(isinstance(candidate, str) and candidate.strip() == "__unknown__" for candidate in candidates)


def resolve_rating_option(value: object, options: list[dict], *, historical: bool = True,
                          label_fallback: bool = True, label_options: list[dict] | None = None) -> dict | None:
    if not historical:
        if not isinstance(value, (str, int, float, bool)) or value == "":
            return None
        return next((option for option in options if option.get("id") is not None and str(option["id"]) == str(value)), None)
    if isinstance(value, list):
        value = next((item for item in value if not _rating_answer_empty(item)), None)
    if isinstance(value, dict):
        ids = tuple(value.get(key) for key in ("option_id", "id", "value"))
        labels = (value.get("label"), *ids)
    else:
        ids = labels = (value,)

    def matches(key, candidate, choices, *, trim=True):
        if not isinstance(candidate, (str, int, float, bool)):
            return []
        raw = str(candidate)
        trimmed = raw.strip()
        if not trimmed or trimmed == "__unknown__":
            return []
        for text in (raw, trimmed) if trim and raw != trimmed else (raw,):
            found = [option for option in choices if option.get("id") not in (None, "__unknown__")
                     and option.get(key) is not None and str(option[key]) == text]
            if found:
                return found
        return []

    snapshot = options if label_options is None else label_options
    for candidate in ids:
        found = matches("id", candidate, snapshot)
        if not found and label_options is not None:
            found = matches("id", candidate, options, trim=False)
        if found:
            return found[0] if len(found) == 1 else None
    if not label_fallback or rating_answer_is_unknown(value):
        return None
    found_by_id = {str(option["id"]): option for candidate in labels for option in matches("label", candidate, snapshot)}
    return next(iter(found_by_id.values())) if len(found_by_id) == 1 else None


def rating_answer_evidence(value, field):
    if field is None:
        return None
    if isinstance(value, list):
        value = next((item for item in value if not _rating_answer_empty(item)), None)
    if _rating_answer_empty(value):
        return None, None
    option = resolve_rating_option(value, field.get("options") or [], label_options=field.get("snapshot_options"))
    if option is not None:
        return str(option["id"]), str(option.get("label") or option.get("code") or option["id"])
    if field.get("allow_unknown") and rating_answer_is_unknown(value):
        return "__unknown__", "不了解"
    return None


def rating_answer_slots(value, field):
    values = value if (field or {}).get("allow_multiple") and isinstance(value, list) else [value]
    return [rating_answer_evidence(item, field) for item in values]


def _project_result_view_answer(field: dict, value: object, *, historical_ratings: bool = False) -> object:
    if field.get("type") == "rich_text":
        if isinstance(value, list):
            return [sanitize_rich_text(item) for item in value]
        return sanitize_rich_text(value) if value is not None else value
    if field.get("type") == "rating":
        options = field.get("options") or []
        if historical_ratings and (option := resolve_rating_option(value, options)) is not None:
            return str(option["id"])
        candidate = value
        if isinstance(candidate, dict):
            candidate = candidate.get("id") or candidate.get("value") or candidate.get("option_id")
        if candidate == "__unknown__" or historical_ratings and rating_answer_is_unknown(value):
            return "__unknown__" if field.get("allow_unknown") else None
        if not historical_ratings and (option := resolve_rating_option(candidate, options, historical=False)) is not None:
            return str(option["id"])
        return None
    if field.get("type") == "tag_with_followup":
        option_ids = {str(option.get("id")) for option in field.get("options") or []}
        if not isinstance(value, dict):
            if isinstance(value, list):
                return {"tags": [str(item) for item in value if str(item) in option_ids]}
            return None
        tags = [str(item) for item in value.get("tags") or [] if str(item) in option_ids]
        projected = {"tags": tags}
        if isinstance(value.get("notes"), dict):
            projected["notes"] = {
                option_id: sanitize_rich_text(value["notes"].get(option_id))
                for option_id in tags
                if value["notes"].get(option_id) is not None
            }
        elif "note" in value:
            projected["note"] = sanitize_rich_text(value.get("note"))
        return projected
    return None


def result_view_content_sources(nodes: list[dict], library: list[dict] | None = None) -> dict:
    finals = [node for node in nodes if node.get("include_final_result")]
    if len(finals) != 1:
        return {}
    final = finals[0]
    identity = (node_role_code(final), frozenset(final.get("executor_types") or []))
    by_id = {_content_identity(content): content for content in library or []}
    sources = {}
    ordered = [final, *sorted((node for node in nodes if node is not final), key=lambda node: node.get("order", 0))]
    for node in ordered:
        if node.get("system") or node.get("node_type") == "result_view":
            continue
        if node is not final and (identity[0] is None or (node_role_code(node), frozenset(node.get("executor_types") or [])) != identity):
            continue
        contents = {
            _content_identity(content): content for content in node.get("content") or []
            if (content.get("content_slot") or "fill") == "fill"
        }
        for content_id in (node.get("content_bindings") or {}).get("fill") or []:
            content_id = str(content_id)
            if content_id in by_id:
                contents.setdefault(content_id, by_id[content_id])
        for content_id, content in contents.items():
            sources.setdefault(content_id, (node, content))
    return {
        content_id: (node, content) for content_id, (node, content) in sources.items()
        if content.get("type") not in {"prompt", "reference"} and any(
            item.get("kind") != "prompt" and (item.get("settings") or {}).get("mode") != "hidden"
            for item in content.get("items") or []
        )
    }


def project_result_view_contents(
    view_template: dict,
    final_template: dict,
    completed_tasks: list[object],
    *,
    employee_no: str | None = None,
    source_templates: list[dict] | None = None,
    source_tasks_by_content: dict | None = None,
) -> list[dict]:
    """Project published content without mixing source-task answer namespaces."""
    sources = result_view_content_sources([
        {**final_template, "include_final_result": True}, *(source_templates or []),
    ])
    source_ids = set(sources)
    source_template = {"content": [content for _, content in sources.values()]}
    view_contents: list[dict] = []
    seen_ids: set[str] = set()
    for content in view_template.get("content") or []:
        if not isinstance(content, dict) or content.get("content_slot") != "view":
            continue
        content_id = _content_identity(content)
        if (content_id in source_ids or content.get("type") == "prompt") and content_id not in seen_ids:
            view_contents.append(deepcopy(content))
            seen_ids.add(content_id)
    for content_id in (view_template.get("content_bindings") or {}).get("view") or []:
        content_id = str(content_id)
        if content_id not in source_ids or content_id in seen_ids:
            continue
        source = sources[content_id][1]
        view_contents.append(deepcopy(source))
        seen_ids.add(content_id)
    schema = _project_result_view_schema(source_template, view_contents)
    if not schema:
        return []

    def submitted(task):
        return (
            (employee_no is None or str(_task_attribute(task, "target_employee_no")) == str(employee_no))
            and _task_attribute(task, "status") == "completed"
            and _task_attribute(task, "submitted_at") is not None
            and _task_attribute(task, "revoked_at") is None
        )
    if source_templates is not None or source_tasks_by_content is not None:
        source_tasks_by_content = source_tasks_by_content or {}
        anchors = [task for task in completed_tasks if submitted(task)]
        if not anchors:
            return []
        merged_schema, merged_answers, field_ids = [], {}, set()
        for section in schema:
            content_id = section["id"]
            owner = sources.get(content_id)
            candidates = source_tasks_by_content.get(content_id, anchors if owner is None or owner[0].get("include_final_result") else [])
            candidates = [task for task in candidates if submitted(task)]
            if not candidates:
                continue
            ids = {field["id"] for field in section.get("fields") or []}
            if field_ids & ids:
                raise HTTPException(409, "CALIBRATION_SOURCE_CONFLICT")
            field_ids.update(ids)
            values = [project_self_summary_answers([section], _task_attribute(task, "answers") or {}, historical_ratings=True)
                      for task in candidates]
            if any(value != values[0] for value in values[1:]):
                raise HTTPException(409, "CALIBRATION_SOURCE_CONFLICT")
            merged_schema.append(section)
            merged_answers.update(values[0])
        if not merged_schema:
            return []
        schema = merged_schema
        completed_tasks = [{"id": _task_attribute(anchors[0], "id"), "target_employee_no": employee_no,
                            "status": "completed", "submitted_at": _task_attribute(anchors[0], "submitted_at"),
                            "answers": merged_answers}]
    contents = []
    for task in completed_tasks:
        if not submitted(task):
            continue
        raw_answers = _task_attribute(task, "answers") or {}
        answers = project_self_summary_answers(schema, raw_answers, historical_ratings=True)
        for section in schema:
            for field in section.get("fields") or []:
                if not section.get("allow_multiple") and field.get("type") == "tag_with_followup" and isinstance(answers.get(field["id"]), list):
                    answers[field["id"]] = {"tags": answers[field["id"]]}
        contents.append({"task_id": _task_attribute(task, "id"), "form_schema": deepcopy(schema), "answers": answers})
    return contents


def iter_self_summary_fields(schema: list[dict]):
    for section in schema:
        yield from section.get("fields") or []


class _RichTextSanitizer(HTMLParser):
    allowed = {"b", "strong", "i", "em", "u", "ol", "ul", "li", "a", "p", "div", "br", "span"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.suppressed = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        if tag in {"script", "style", "iframe", "object", "embed"}:
            self.suppressed += 1
            return
        if self.suppressed or tag not in self.allowed:
            return
        rendered_attrs = ""
        if tag == "a":
            href = next((value or "" for name, value in attrs if name == "href"), "")
            if urlparse(href).scheme.lower() in {"http", "https", "mailto"}:
                rendered_attrs = f' href="{escape(href, quote=True)}" rel="noopener noreferrer"'
        else:
            classes = {
                "div": {"ace-line", "list-div", "list-indent1"},
                "ol": {"list-number1", "r-list", "r-list-number"},
                "ul": {"list-bullet1", "r-list", "r-list-bullet"},
            }
            for name, value in attrs:
                if name == "class" and tag in classes:
                    value = " ".join(item for item in (value or "").split() if item in classes[tag])
                elif tag in {"ol", "ul", "li"} and name in {"start", "data-start", "data-origin-start"}:
                    if not value or len(value) > 6 or value.startswith("0") or not value.isascii() or not value.isdecimal():
                        continue
                elif tag == "div" and ((name == "data-node" and value == "true") or (name == "dir" and value == "auto")):
                    pass
                elif tag == "span" and name in {"data-string", "data-enter", "data-leaf"} and value == "true":
                    pass
                else:
                    continue
                if value:
                    rendered_attrs += f' {name}="{escape(value, quote=True)}"'
        self.parts.append(f"<{tag}{rendered_attrs}>")

    def handle_endtag(self, tag: str):
        if tag in {"script", "style", "iframe", "object", "embed"} and self.suppressed:
            self.suppressed -= 1
            return
        if not self.suppressed and tag in self.allowed and tag != "br":
            self.parts.append(f"</{tag}>")

    def handle_data(self, data: str):
        if not self.suppressed:
            self.parts.append(escape(data))


def sanitize_rich_text(value: object) -> str:
    sanitizer = _RichTextSanitizer()
    sanitizer.feed(str(value or ""))
    sanitizer.close()
    return "".join(sanitizer.parts)


def _repeatable_values(section: dict, field: dict, value: object) -> list[object]:
    if not section.get("allow_multiple"):
        return [value]
    if field.get("type") == "tag_with_followup" and isinstance(value, list) and all(isinstance(item, str) for item in value):
        return [value]
    return value if isinstance(value, list) else [value]


def self_summary_instance_count(section: dict, answers: dict) -> int:
    if not section.get("allow_multiple"):
        return 1
    return max((len(_repeatable_values(section, field, answers.get(field["id"]))) for field in section.get("fields") or []), default=1)


def self_summary_field_value(section: dict, field: dict, answers: dict, index: int) -> object:
    values = _repeatable_values(section, field, answers.get(field["id"]))
    return values[index] if index < len(values) else None


def iter_self_summary_field_instances(schema: list[dict], answers: dict):
    for section in schema:
        for index in range(self_summary_instance_count(section, answers)):
            for field in section.get("fields") or []:
                yield section, field, index, self_summary_field_value(section, field, answers, index)


def self_summary_instance_unknown(section: dict, answers: dict, index: int) -> bool:
    return any(
        field.get("type") == "rating" and field.get("allow_unknown") is True
        and self_summary_field_value(section, field, answers, index) == "__unknown__"
        for field in section.get("fields") or []
    )


def _sanitize_field_value(field: dict, value: object) -> object:
    if field.get("type") == "rating" and value == "__unknown__" and field.get("allow_unknown") is not True:
        raise HTTPException(status_code=400, detail={"code": "VALIDATION_FAILED", "field_id": field["id"]})
    if field.get("type") == "rich_text" and value is not None:
        return sanitize_rich_text(value)
    if field.get("type") == "tag_with_followup":
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            option_ids = {str(option.get("id")) for option in field.get("options") or []}
            return [item for item in value if item in option_ids]
        return _project_result_view_answer(field, value)
    return value


def sanitize_self_summary_answers(schema: list[dict], answers: dict) -> dict:
    sanitized: dict = {}
    for section in schema:
        for field in section.get("fields") or []:
            field_id = field["id"]
            if field.get("readonly"):
                continue
            if field_id not in answers:
                continue
            value = answers[field_id]
            values = _repeatable_values(section, field, value)
            if section.get("allow_multiple") and (not (field.get("type") == "tag_with_followup" and isinstance(value, list) and all(isinstance(item, str) for item in value))):
                sanitized[field_id] = [_sanitize_field_value(field, item) for item in values]
            else:
                sanitized[field_id] = _sanitize_field_value(field, value)
    return sanitized


def project_self_summary_answers(schema: list[dict], answers: dict, *, include_readonly: bool = False, historical_ratings: bool = False) -> dict:
    projected = {}
    for section in schema:
        for field in section.get("fields") or []:
            field_id = field["id"]
            if field_id not in answers or (field.get("readonly") and not include_readonly):
                continue
            value = answers[field_id]
            if field.get("type") == "tag_with_followup" and isinstance(value, list) and all(isinstance(item, str) for item in value):
                option_ids = {str(option.get("id")) for option in field.get("options") or []}
                projected[field_id] = [item for item in value if item in option_ids]
            elif section.get("allow_multiple") and isinstance(value, list):
                projected[field_id] = [_project_result_view_answer(field, item, historical_ratings=historical_ratings) for item in value]
            else:
                result = _project_result_view_answer(field, value, historical_ratings=historical_ratings)
                if result is not None:
                    projected[field_id] = result
    return projected


def self_summary_value_empty(field: dict, value: object) -> bool:
    if field.get("type") == "tag_with_followup":
        if not isinstance(value, dict) or not value.get("tags"):
            return True
        notes = value.get("notes")
        if isinstance(notes, dict):
            return any(
                option.get("required", False) and self_summary_value_empty({"type": "rich_text"}, notes.get(option.get("id")))
                for option in field.get("options") or []
                if option.get("id") in value["tags"]
            )
        return any(
            option.get("required", False) and self_summary_value_empty({"type": "rich_text"}, value.get("note"))
            for option in field.get("options") or []
            if option.get("id") in value["tags"]
        )
    if not isinstance(value, str):
        return not value
    import re
    text = re.sub(r"<[^>]+>", "", value)
    return not unescape(text).replace("​", "").strip()


def self_summary_field_requires_value(field: dict, value: object) -> bool:
    if field.get("readonly"):
        return False
    return bool(field.get("required")) or (
        field.get("type") == "tag_with_followup"
        and isinstance(value, dict)
        and any(option.get("required", False) and option.get("id") in value.get("tags", []) for option in field.get("options") or [])
    )


def resolve_self_summary_content(template: dict, content_library: list[dict]) -> dict:
    resolved = deepcopy(template)
    bindings = resolved.get("content_bindings") or {}
    library = {str(content.get("content_id") or content.get("id")): content for content in content_library}
    inline_contents = resolved.get("content") or []
    if inline_contents:
        # Inline node content is the local authority. Bindings only seed missing content.
        inline_ids = {
            str(content.get("content_id") or content.get("id"))
            for content in inline_contents
            if isinstance(content, dict) and (content.get("content_id") or content.get("id")) is not None
        }
        contents = deepcopy(inline_contents)
        appended_ids: set[str] = set()
        ordered_slots = [slot for slot in ("fill", "reference", "adjustment", "view") if slot in bindings]
        ordered_slots.extend(slot for slot in bindings if slot not in ordered_slots)
        for slot in ordered_slots:
            for content_id in bindings.get(slot) or []:
                key = str(content_id)
                if key in inline_ids or key in appended_ids:
                    continue
                content = library.get(key)
                if content:
                    contents.append({**deepcopy(content), "content_slot": slot})
                    appended_ids.add(key)
        resolved["content"] = contents
        return resolved
    contents: list[dict] = []
    ordered_slots = [slot for slot in ("fill", "reference", "adjustment", "view") if slot in bindings]
    ordered_slots.extend(slot for slot in bindings if slot not in ordered_slots)
    for slot in ordered_slots:
        for content_id in bindings.get(slot) or []:
            content = library.get(str(content_id))
            if content:
                contents.append({**deepcopy(content), "content_slot": slot})
    resolved["content"] = contents
    return resolved
