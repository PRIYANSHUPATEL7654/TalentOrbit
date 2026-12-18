import re
from types import SimpleNamespace

import pytest

from app import assessment_service
from app.assessment_service import AssessmentQuestion, AssessmentQuestionSet, generate_assessment_questions


def make_job(count):
    return SimpleNamespace(
        id=1, title="Backend Engineer", description="Build FastAPI services.",
        required_skills=["Python"], minimum_experience=2,
        assessment_question_count=count, assessment_duration_minutes=60,
    )


def question(text):
    return AssessmentQuestion(
        question=text, options=["A option", "B option", "C option", "D option"],
        correct_option=1, explanation="B is right.", topic="Python", difficulty="medium",
    )


@pytest.fixture
def gemini(monkeypatch):
    state = {"prompts": [], "duplicate_first": False}

    def fake_generate(prompt, schema, **kwargs):
        state["prompts"].append(prompt)
        count = int(re.search(r"Create exactly (\d+)", prompt).group(1))
        batch = len(state["prompts"])
        texts = [f"Unique question {batch}-{i} about Python?" for i in range(count)]
        if state["duplicate_first"] and batch == 2:
            texts[0] = "Unique question 1-0 about Python?"  # repeats batch 1
        return AssessmentQuestionSet(questions=[question(t) for t in texts])

    monkeypatch.setattr(assessment_service, "generate_structured", fake_generate)
    monkeypatch.setattr(assessment_service.settings, "gemini_api_key", "key")
    return state


def test_45_questions_are_generated_in_three_batches(gemini):
    questions = generate_assessment_questions(make_job(45))

    assert len(questions) == 45
    assert len({q["question"] for q in questions}) == 45
    assert [int(re.search(r"Create exactly (\d+)", p).group(1)) for p in gemini["prompts"]] == [15, 15, 15]
    # Later batches are told which questions already exist.
    assert "QUESTIONS ALREADY IN THIS ASSESSMENT" not in gemini["prompts"][0]
    assert "Unique question 1-0" in gemini["prompts"][1]


def test_duplicates_across_batches_are_replaced(gemini):
    gemini["duplicate_first"] = True
    questions = generate_assessment_questions(make_job(30))

    assert len(questions) == 30
    assert len({q["question"] for q in questions}) == 30
    assert len(gemini["prompts"]) == 3  # one extra small batch to refill
    assert "Create exactly 1 " in gemini["prompts"][2]


def test_small_assessments_use_a_single_request(gemini):
    assert len(generate_assessment_questions(make_job(5))) == 5
    assert len(gemini["prompts"]) == 1
