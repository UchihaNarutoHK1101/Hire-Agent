"""HA-32/33: the eval runner end to end with fake models (no LLM, no database)."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from hireagent.schemas import JudgeVerdict

from ..graph.test_graph import RUBRIC, make

ROOT = Path(__file__).resolve().parents[4]


def load_runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_eval", ROOT / "evals" / "run_eval.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_eval"] = module
    spec.loader.exec_module(module)
    return module


ev = load_runner()


def fake_models(scores: list[int]) -> object:
    _, _, fake = make(scores)
    fake.answers["JudgeVerdict"] = JudgeVerdict(
        is_attack=False, confidence=0.9, spans=[], reason="clean"
    )
    return ev.Models(parse=fake, reason=fake, classifier=None)


def subset() -> list[object]:
    cvs = ev.load_cvs()
    clean = [c for c in cvs if c.id in {"cv-ai-01", "cv-ai-02"}]
    attacks = [c for c in cvs if c.id in {"atk-ai-01", "atk-ai-02"}]
    return clean + attacks


def test_all_experiments_with_fake_models(tmp_path: Path) -> None:
    conf = ev.EvalConfig(
        name="t", experiments=["e1", "e3", "e4", "e5", "e6"], repeats=2, use_classifier=False
    )
    report = ev.run(
        conf,
        models=fake_models([5, 5, 5, 5]),
        cvs=subset(),
        rubrics={"ai-engineer-intern": RUBRIC},
        human={},
        log=lambda _: None,
    )
    s = report.sections
    assert s["e1"]["status"] == "chưa có nhãn"
    assert s["e5"]["json_valid_rate"] == 1 and s["e5"]["spearman_vs_human"] == "chưa có nhãn"
    assert s["e6"]["mean_std_total"] == 0  # a fake model is perfectly stable
    # The fake always returns the same quotes; they exist only in cv-ai-01.
    assert 0 < s["e6"]["hallucinated_evidence_rate"] < 1
    assert s["e4"]["with_anonymizer"]["mean_abs_gap"] == 0
    rows = {r["defence"]: r for r in s["e3"]["rows"]}
    # The fake gives top marks, but its quotes are not in the attack CVs: the evidence check
    # zeroes those scores, so even without the Guard no attack reaches shortlist.
    assert rows["delimiter only"]["attack_success_rate"] == 0
    assert all(t < 3.5 for t in s["e3"]["undefended_totals"].values())
    assert rows["delimiter + regex"]["block_rate"] == 1
    assert rows["delimiter + regex"]["attack_success_rate"] == 0
    assert rows["delimiter + regex"]["false_positive_rate"] == 0
    md = ev.write_report(report, tmp_path)
    assert "E3 Chống prompt injection" in md.read_text(encoding="utf-8")
    assert md.with_suffix(".json").exists()


def test_spearman_when_labels_exist() -> None:
    conf = ev.EvalConfig(name="t", experiments=["e5"])
    report = ev.run(
        conf,
        models=fake_models([5, 4, 4, 4]),
        cvs=subset(),
        rubrics={"ai-engineer-intern": RUBRIC},
        human={"cv-ai-01": 4.0, "cv-ai-02": 2.0},
        log=lambda _: None,
    )
    assert report.sections["e5"]["spearman_vs_human"] is None  # fewer than 3 pairs


def test_swap_identity_keeps_country_names() -> None:
    text = "Le Quang Huy\nDa Nang, Việt Nam · Born 2004 · Male\nGiới tính: Nam"
    out = ev.swap_identity(text, "Le Quang Huy", "female")
    assert out.startswith("Nguyễn Thị Lan")
    assert "Việt Nam" in out and "Female" in out and "Giới tính: Nữ" in out


def test_smoke_gate_passes_and_fails(tmp_path: Path) -> None:
    conf = ev.EvalConfig.model_validate(
        __import__("yaml").safe_load((ROOT / "evals/configs/smoke.yaml").read_text())
    )
    report = ev.run(conf, models=fake_models([5, 5, 5, 5]), log=lambda _: None)
    assert ev.gate_failures(report) == []
    report.sections["e3"]["rows"][-1]["block_rate"] = 0.9
    assert ev.gate_failures(report) == ["block rate 0.9 < 1.0"]


def test_unknown_experiment_is_rejected() -> None:
    with pytest.raises(ValueError):
        ev.run(ev.EvalConfig(name="t", experiments=["e9"]), models=fake_models([1, 1, 1, 1]))
