import uuid

import pytest
from pydantic import ValidationError

from src.schemas.attack_vector_scheme import (
    AttackVector,
    ResponseAttackVector,
    VectorProposal,
)


def make_attack_vector(**overrides) -> AttackVector:
    fields = dict(
        name="vsftpd 2.3.4 backdoor",
        description="vsftpd 2.3.4 backdoor",
        project_id=uuid.uuid4(),
        target_id=uuid.uuid4(),
    )
    fields.update(overrides)
    return AttackVector(**fields)


def make_proposal(**overrides) -> VectorProposal:
    fields = dict(name="vsftpd 2.3.4 backdoor", description="banner shows 2.3.4")
    fields.update(overrides)
    return VectorProposal(**fields)


def test_extra_tool_groups_round_trips_through_the_model():
    vector = make_attack_vector(extra_tool_groups=["ftp", "ssh"])

    assert vector.extra_tool_groups == ["ftp", "ssh"]


def test_extra_tool_groups_defaults_to_none_not_empty_list():
    assert make_attack_vector().extra_tool_groups is None


def test_response_attack_vector_exposes_name_port_and_description():
    vector = make_attack_vector(name="vsftpd", port=21, description="banner 2.3.4")

    response = ResponseAttackVector.model_validate(vector)

    assert response.name == "vsftpd"
    assert response.port == 21
    assert response.description == "banner 2.3.4"


def test_proposal_rejects_blank_name():
    with pytest.raises(ValidationError):
        make_proposal(name="   ")


def test_proposal_accepts_name_at_max_length():
    assert make_proposal(name="n" * 80).name == "n" * 80


def test_proposal_rejects_name_over_max_length():
    with pytest.raises(ValidationError):
        make_proposal(name="n" * 81)


def test_proposal_port_defaults_to_none():
    assert make_proposal().port is None


@pytest.mark.parametrize("port", [1, 65535])
def test_proposal_accepts_port_bounds(port):
    assert make_proposal(port=port).port == port


@pytest.mark.parametrize("port", [0, 65536])
def test_proposal_rejects_port_outside_bounds(port):
    with pytest.raises(ValidationError):
        make_proposal(port=port)


def test_proposal_rejects_blank_description():
    with pytest.raises(ValidationError):
        make_proposal(description="  \n ")


def test_proposal_accepts_description_at_max_length():
    assert len(make_proposal(description="d" * 2000).description) == 2000


def test_proposal_rejects_description_over_max_length():
    with pytest.raises(ValidationError):
        make_proposal(description="d" * 2001)


def test_proposal_strips_surrounding_whitespace():
    proposal = make_proposal(name="  vsftpd  ", description="\n banner 2.3.4 \n")

    assert proposal.name == "vsftpd"
    assert proposal.description == "banner 2.3.4"
