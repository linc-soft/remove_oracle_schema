"""模型测试：目标回显与预览文本。"""

from oracle_cleaner.core.models import DbTarget, DropPlan, PlanAction


def test_target_display_echoes_instance():
    target = DbTarget(host="db1", port=1521, service_name="pdb1", user="system")
    assert "db1" in target.display()
    assert "pdb1" in target.display()
    assert "system" in target.display()
    assert "password" not in target.display().lower()


def test_dsn_format():
    target = DbTarget(host="db1", port=1522, service_name="ORCL")
    assert target.dsn() == "db1:1522/ORCL"


def test_plan_preview_contains_confirm_hint():
    plan = DropPlan(
        target_display="t",
        actions=[PlanAction(description="删", sql="DROP X")],
        expected_confirm_text="X",
    )
    text = plan.preview()
    assert "DROP X" in text
    assert "X" in text
