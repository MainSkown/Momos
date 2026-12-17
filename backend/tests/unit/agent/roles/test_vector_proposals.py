"""agent_tools/roles/vector_proposals.py - shared dedup and result formatting."""

from src.core.agent.agent_tools.roles.vector_proposals import (
    dedup_batch,
    format_proposal_result,
    vector_key,
    vector_label,
)
from src.schemas.attack_vector_scheme import VectorProposal


def proposal(name: str, port: int | None = None) -> VectorProposal:
    return VectorProposal(name=name, port=port, description="evidence")


def never_known(_: VectorProposal) -> bool:
    return False


def test_same_name_different_port_are_distinct():
    new, duplicates = dedup_batch([proposal("ssh", 22), proposal("ssh", 2222)], never_known)

    assert [p.port for p in new] == [22, 2222]
    assert duplicates == []


def test_same_name_same_port_is_a_duplicate():
    first, second = proposal("ssh", 22), proposal("ssh", 22)

    new, duplicates = dedup_batch([first, second], never_known)

    assert new == [first]
    assert duplicates == [second]


def test_name_is_compared_case_insensitively_and_ignoring_whitespace():
    assert vector_key("  VSFTPD Backdoor ", 21) == vector_key("vsftpd backdoor", 21)


def test_port_none_and_port_21_are_distinct():
    new, duplicates = dedup_batch([proposal("ftp"), proposal("ftp", 21)], never_known)

    assert len(new) == 2
    assert duplicates == []


def test_in_batch_duplicates_collapse_to_the_first_and_keep_input_order():
    a, b, a_again = proposal("a", 1), proposal("b", 2), proposal("A", 1)

    new, duplicates = dedup_batch([a, b, a_again], never_known)

    assert new == [a, b]
    assert duplicates == [a_again]


def test_is_known_is_called_once_per_distinct_key_and_not_for_in_batch_repeats():
    seen: list[VectorProposal] = []

    def record(p: VectorProposal) -> bool:
        seen.append(p)
        return False

    first = proposal("a", 1)
    dedup_batch([first, proposal("a", 1), proposal("b", 2), proposal("A", 1)], record)

    assert [vector_key(p.name, p.port) for p in seen] == [("a", 1), ("b", 2)]
    assert seen[0] is first


def test_proposal_reported_known_goes_to_duplicates():
    known, fresh = proposal("a", 1), proposal("b", 2)

    new, duplicates = dedup_batch([known, fresh], lambda p: p is known)

    assert new == [fresh]
    assert duplicates == [known]


def test_label_includes_the_port_when_set():
    assert vector_label("vsftpd backdoor", 21) == "vsftpd backdoor (port 21)"


def test_label_is_just_the_name_without_a_port():
    assert vector_label("vsftpd backdoor", None) == "vsftpd backdoor"


def test_result_lists_recorded_only():
    assert format_proposal_result(["a", "b"], []) == "Recorded 2 attack vector(s):\n- a\n- b"


def test_result_lists_duplicates_only():
    assert (
        format_proposal_result([], ["a"])
        == "Skipped 1 already-proposed duplicate(s):\n- a"
    )


def test_result_lists_recorded_then_duplicates():
    assert format_proposal_result(["a"], ["b", "c"]) == (
        "Recorded 1 attack vector(s):\n- a\n"
        "Skipped 2 already-proposed duplicate(s):\n- b\n- c"
    )


def test_result_is_empty_when_nothing_to_report():
    assert format_proposal_result([], []) == ""
