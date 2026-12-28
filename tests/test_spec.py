"""Tests for step 8.1. The brief and the spec are files in quality_gate/data: nothing is asked of a person here."""

import pytest

from quality_gate.spec import (
    BriefCriterion,
    Owners,
    cases_required,
    criterion_problems,
    load_brief,
    load_spec,
    spec_from_brief,
    spec_hash,
)

BRIEF = load_brief()
SPEC = load_spec()
Q4 = BRIEF.criteria[3]


def criterion(**fields):
    return Q4.model_copy(update=fields)


# criterion_problems


def test_every_criterion_of_the_brief_is_ready():
    assert [criterion_problems(item) for item in BRIEF.criteria] == [[]] * 6


def test_a_criterion_with_no_owner_is_refused_on_both_sides():
    assert criterion_problems(criterion(owners=None)) == [
        "Q4 has no owner at the customer",
        "Q4 has no owner at the supplier",
    ]


def test_an_owner_of_only_spaces_is_no_owner():
    owners = Owners(customer="  ", supplier="Engagement lead, quality gate team")
    assert criterion_problems(criterion(owners=owners)) == ["Q4 has no owner at the customer"]
    owners = Owners(customer="Compliance officer, acme-logistics", supplier="")
    assert criterion_problems(criterion(owners=owners)) == ["Q4 has no owner at the supplier"]


def test_one_person_never_owns_both_sides():
    owners = Owners(customer="Engagement lead, quality gate team", supplier=" engagement LEAD, quality gate team ")
    assert criterion_problems(criterion(owners=owners)) == ["Q4 has one person as both owners"]


def test_a_metric_is_one_the_gate_measures():
    assert criterion_problems(criterion(metric=None)) == ["Q4 has no metric"]
    assert criterion_problems(criterion(metric="   ")) == ["Q4 has no metric"]
    assert criterion_problems(criterion(metric="happiness")) == ["Q4: happiness is not a metric the gate measures"]


def test_a_golden_set_is_named_with_its_version():
    for name in (None, "logistics-stress", "logistics-stress@v0", "Logistics-Stress@v1"):
        assert criterion_problems(criterion(golden_set=name)) == ["Q4 names no golden set version"], name
    assert criterion_problems(criterion(golden_set="logistics-stress@v12")) == []


def test_a_bar_is_above_0_and_at_most_1():
    for bar in (None, 0.0, -0.1, 1.01):
        assert criterion_problems(criterion(bar=bar)) == ["Q4 gives no bar above 0 and at most 1"], bar
    assert criterion_problems(criterion(bar=1.0)) == []


def test_a_criterion_lists_its_slices():
    assert criterion_problems(criterion(slices=[])) == ["Q4 lists no slices"]


def test_every_problem_is_named_at_once_in_order():
    empty = BriefCriterion(id="Q9", words="It should be good.")
    assert criterion_problems(empty) == [
        "Q9 has no metric",
        "Q9 names no golden set version",
        "Q9 gives no bar above 0 and at most 1",
        "Q9 lists no slices",
        "Q9 has no owner at the customer",
        "Q9 has no owner at the supplier",
    ]


# spec_from_brief


def test_the_brief_becomes_version_1_of_the_spec_in_the_data_folder():
    spec = spec_from_brief(BRIEF)
    assert spec == SPEC
    assert (spec.id, spec.version, spec.judge.accepted_slices) == ("quality-gate-spec", 1, [])
    assert [item.text for item in spec.criteria] == [item.words for item in BRIEF.criteria]
    assert spec_hash(spec) == "b62806a23193271de093191ec78b39bf8c0fd5a203c5cb91696ac96e08997266"


def test_a_brief_with_any_problem_writes_no_spec_and_names_every_problem():
    criteria = [*BRIEF.criteria]
    criteria[3] = criterion(owners=None)
    criteria[5] = criteria[5].model_copy(update={"id": "Q1", "bar": 0.0})
    with pytest.raises(ValueError) as raised:
        spec_from_brief(BRIEF.model_copy(update={"criteria": criteria}))
    assert str(raised.value) == (
        "Q4 has no owner at the customer; Q4 has no owner at the supplier; "
        "Q1 gives no bar above 0 and at most 1; Q1 is used twice"
    )


# cases_required


def test_each_criterion_needs_the_cases_that_show_its_bar_and_a_minimum_per_slice():
    needs = cases_required(SPEC, BRIEF.minimum_per_slice)
    assert [(need.criterion, need.total, need.per_slice) for need in needs] == [
        ("Q1", 35, 5),
        ("Q2", 35, 5),
        ("Q3", 35, 5),
        ("Q4", None, 5),
        ("Q5", 35, 5),
        ("Q6", 16, 5),
    ]


def test_a_bar_of_1_has_no_number_of_cases_that_shows_it():
    spec = SPEC.model_copy(update={"criteria": [SPEC.criteria[0].model_copy(update={"bar": 1.0})]})
    assert cases_required(spec, 3)[0].total is None
    spec = SPEC.model_copy(update={"criteria": [SPEC.criteria[0].model_copy(update={"bar": 0.95})]})
    assert cases_required(spec, 3)[0].total == 73
