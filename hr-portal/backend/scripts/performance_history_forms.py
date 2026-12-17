from html import escape

from app.performance.assessment_roles import ROLE_LINE_MANAGER, ROLE_REVIEWEE, normalize_executor_identity


def _option_ids(options):
    codes = {"1星", "2星", "3星-", "3星", "3星+", "4星", "5星"}
    ids = {item["code"]: item["id"] for item in options}
    if (len(options) != len(codes) or ids.keys() != codes or len(set(ids.values())) != len(codes)
            or not all(isinstance(value, str) and value.strip() for value in ids.values())):
        raise ValueError("绩效评级档位不完整或存在歧义")
    return ids


def history_nodes(options):
    _option_ids(options)
    nodes = []

    def add(key, kind, name, content, final=False):
        node = dict(node_id=key, node_type=kind, name=name, node_order=len(nodes) + 1)
        template = normalize_executor_identity({
            **node, "content": content, "include_final_result": final,
            "executor_role_code": ROLE_LINE_MANAGER if final else ROLE_REVIEWEE,
        })
        nodes.append({**node, "config": {"template": template}})

    add("work", "work_summary", "填写工作总结", [{
        "content_id": "work", "content_slot": "fill", "type": "work_summary", "name": "工作总结",
        "items": [{"id": "work", "kind": "fill", "label": "重点工作"}],
    }])
    for key, title in (("self", "自评"), ("final", "终评")):
        add(key, "evaluation", title, [{
            "content_id": key, "content_slot": "fill", "type": "assessment", "name": title,
            "items": [
                {"id": f"{key}_rating", "kind": "rating", "label": "绩效评级", "options": options},
                {"id": f"{key}_good", "kind": "fill", "label": "做得好的"},
                {"id": f"{key}_improve", "kind": "fill", "label": "待改进的"},
            ],
        }], final=key == "final")
    add("view", "result_view", "查看绩效结果", [
        {"content_id": "final", "content_slot": "view"},
        *({"content_id": f"ref-{key}", "content_slot": "reference", "type": "reference",
           "reference_kind": "node", "reference_value": key} for key in ("work", "self")),
    ])
    return nodes


def _text(value):
    return escape(value.replace("\r\n", "\n").replace("\r", "\n")).replace("\n", "<br>")


def history_answers(row, options):
    ids = _option_ids(options)
    answers = [{"work": _text(row["重点工作"])} if row["重点工作"] else None]
    for key, title in (("self", "自评"), ("final", "终评")):
        code = row[f"{title}-绩效等级"]
        good = row[f"{title}-做得好的"]
        improve = row[f"{title}-待改进的"]
        if not any((code, good, improve)):
            answers.append(None)
        elif code not in ids or not good or not improve:
            raise ValueError(f"{title}等级未知或数据不完整")
        else:
            answers.append({f"{key}_rating": ids[code], f"{key}_good": _text(good), f"{key}_improve": _text(improve)})
    return answers
