from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.performance import projects_router as routes
from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot
from app.performance.result_service import resolve_effective_result
from app.performance.self_summary_service import project_result_view_contents
from scripts.performance_history_forms import history_answers, history_nodes


OPTIONS = [{"id": f"level-{n}", "code": code, "label": f"档位{n}"}
           for n, code in enumerate(("1星", "2星", "3星-", "3星", "3星+", "4星", "5星"))]
ROW = {"重点工作": "A & B\r\n<iframe>", "自评-绩效等级": "4星", "自评-做得好的": "自评1", "自评-待改进的": "自评2",
       "终评-绩效等级": "3星+", "终评-做得好的": "<script>x</script>", "终评-待改进的": "终评2"}


@pytest.mark.asyncio
async def test_history_readback_through_final_result_report_and_employee_regions():
    nodes = [PerformanceProjectNodeSnapshot(id=i, project_id=1, **values)
             for i, values in enumerate(history_nodes(OPTIONS), 1)]
    tasks = [PerformanceNodeTask(id=node.id, node_snapshot_id=node.id, task_kind=node.node_type,
                                 status="completed", submitted_at=datetime.now(timezone.utc), answers=answers,
                                 project_id=1, member_snapshot_id=2, target_employee_no="E", cycle_ref="C")
             for node, answers in zip(nodes, history_answers(ROW, OPTIONS))]
    project = SimpleNamespace(id=1, cycle_ref="C")
    db = AsyncMock()
    final = routes._final_result_snapshot(nodes)
    assert final is nodes[2] and routes._report_self_node(nodes[1])
    assert not routes._report_self_node(final)
    schema = await routes._matrix_node_schema(final, project, db)
    assert routes._result_ready([tasks[2]], schema)
    assert routes._task_rating_values(tasks[2], routes._task_rating_metadata(schema))["rating:final_rating"]["label"] == "3星+"
    result = resolve_effective_result(nodes, tasks)
    assert result["source_task"] is tasks[2]
    assert result["answers"] == {"final_rating": "level-4", "final_good": "&lt;script&gt;x&lt;/script&gt;", "final_improve": "终评2"}
    contents = project_result_view_contents(nodes[3].config["template"], final.config["template"], [tasks[2]], employee_no="E")
    db.scalar.side_effect = nodes[:2]
    results = [Mock(), Mock()]
    for rows, task in zip(results, tasks):
        rows.scalars.return_value.all.return_value = [task]
    db.execute.side_effect = results
    regions = await routes._employee_result_regions(project, nodes[3], [tasks[2]], contents, "E", None, db)
    assert [region["contents"][0]["answers"] for region in regions] == [result["answers"],
        {"work": "A &amp; B<br>&lt;iframe&gt;"}, {"self_rating": "level-5", "self_good": "自评1", "self_improve": "自评2"}]


@pytest.mark.parametrize("stage, index", [("自评", 1), ("终评", 2)])
def test_unfilled_stage_does_not_create_task_or_lose_other_stage(stage, index):
    row = {key: "" if key.startswith(stage) or key == "重点工作" else value for key, value in ROW.items()}
    answers = history_answers(row, OPTIONS)
    assert answers[0] is None and answers[index] is None and answers[3-index]
    with pytest.raises(ValueError):
        history_answers({**row, f"{stage}-做得好的": "残留"}, OPTIONS)


def test_reject_unknown_rating_and_ambiguous_options():
    with pytest.raises(ValueError):
        history_answers({**ROW, "终评-绩效等级": "未知"}, OPTIONS)
    with pytest.raises(ValueError):
        history_nodes([*OPTIONS[:-1], OPTIONS[0]])
    with pytest.raises(ValueError):
        history_nodes([*OPTIONS[:-1], {**OPTIONS[-1], "id": OPTIONS[0]["id"]}])
