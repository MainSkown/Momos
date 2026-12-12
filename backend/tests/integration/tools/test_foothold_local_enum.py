"""§1.4a tier 2-adjacent (docs/testing-plan.md) - K1's bundled local-enum
script (backend/kali_assets/linpeas.sh), deployed via KaliManger.
_deploy_local_enum_script, and foothold_scouting_tools.create_local_enum_
tool invoking it over a real session.

Runs against a dedicated, throwaway `alpine` container - not the shared
`pentest_tools_image` (tools/conftest.py's live_kali_session, which has no
bash/momos user baked in, same reasoning generic_container's own docstring
gives for test_kali_session.py) and not production's full `kalilinux/
kali-rolling` (too slow to pull/configure for this one script, and
_configure_container's apt-get/useradd/setcap steps are irrelevant here).
Only the one new K1 step (_deploy_local_enum_script) is exercised against
this container, mirroring live_kali_session/generic_container's own
precedent of skipping the Debian-specific setup entirely for a tier that
doesn't need it.

No real LLM/db_manager call happens here: local_enum.sh's own binary name
is not in _NETWORK_FACING_BINARIES (category/common.py), so _maybe_condense
returns the capped raw output directly without ever reaching _parse_output -
the same "no test may require a real LLM" rule every other tier-2 file
already follows."""

import uuid

import docker
import docker.errors
import pytest

from src.core.agent import agent_tools
from src.core.agent.agent_tools.roles.foothold_scouting_tools import (
    LOCAL_ENUM_TOOL_NAME,
    create_local_enum_tool,
)
from src.core.kali_integration.kali_manager import (
    KALI_USERS,
    LOCAL_ENUM_SCRIPT_DEPLOY_PATH,
    KaliManger,
)

PROJECT_ID = "test-project-local-enum"
TARGET_ID = "test-target-local-enum"
AGENT_RUN_ID = "test-run-local-enum"


@pytest.fixture(scope="module")
def local_enum_container():
    """A plain alpine container with bash and a momos user - the same
    minimum generic_container (tests/integration/conftest.py) sets up for
    test_kali_session.py's own tier, but a dedicated instance here rather
    than sharing that one: that fixture's own docstring scopes it to
    test_kali_session.py only, and this file additionally needs
    _deploy_local_enum_script run against it, which that one never does."""
    client = docker.from_env()
    name = f"momos-test-local-enum-{uuid.uuid4().hex[:8]}"
    container = client.containers.run(
        "alpine:3.21",
        name=name,
        detach=True,
        tty=True,
        remove=True,
    )
    try:
        for setup_cmd in (
            ["apk", "add", "--no-cache", "bash"],
            ["adduser", "-D", "momos"],
        ):
            result = container.exec_run(setup_cmd, user="root")
            if result.exit_code != 0:
                raise RuntimeError(
                    f"local_enum_container setup command {setup_cmd} failed: "
                    f"{result.output.decode(errors='replace')}"
                )
        yield container
    finally:
        try:
            container.stop(timeout=5)
        except docker.errors.NotFound:
            pass


@pytest.fixture(scope="module")
async def manager(local_enum_container):
    """One real KaliManger for the module, deploying ONLY K1's new step
    (_deploy_local_enum_script) - never the full _configure_container,
    same reasoning test_kali_session.py's own module-scoped `manager`
    fixture gives for skipping it against a non-Debian image.

    Explicit sweep-task teardown (NOT the full stop(), which would also
    stop local_enum_container - that fixture owns the container's
    lifecycle, this one only owns the manager) - same reasoning (and same
    swallowed RuntimeError) as live_kali_session's own teardown in
    tools/conftest.py: without it, _sweep_idle_sessions (started on this
    fixture's own loop by the first test that opens a session) outlives
    every per-test loop pytest-asyncio tears down, and is unreachable to
    cancel from whatever loop eventually garbage-collects this fixture."""
    instance = KaliManger(container_name=local_enum_container.name, packages=())
    instance.container = local_enum_container
    instance._deploy_local_enum_script()
    yield instance
    try:
        await instance.close_all_sessions()
        if instance._session_sweep_task is not None:
            instance._session_sweep_task.cancel()
            instance._session_sweep_task = None
    except RuntimeError:
        pass


@pytest.fixture(autouse=True)
async def _clean_sessions(manager):
    """Same per-test session reset test_kali_session.py's own
    `_clean_sessions` uses - this module-scoped manager's sessions dict
    must not leak a still-open "default" session across tests."""
    await manager.close_all_sessions()
    yield
    await manager.close_all_sessions()


def _tools_by_name(tools) -> dict:
    return {t.name: t for t in tools}


async def _invoke(tool, **args):
    return await tool.ainvoke(
        {"name": tool.name, "args": args, "id": "test-call", "type": "tool_call"}
    )


@pytest.mark.live_tools
class TestLocalEnumScriptDeployment:
    def test_deployed_script_exists_and_is_executable(self, manager):
        output = manager._exec_in_container(
            f"test -x {LOCAL_ENUM_SCRIPT_DEPLOY_PATH} && echo DEPLOYED_OK"
        )
        assert "DEPLOYED_OK" in output


@pytest.mark.live_tools
@pytest.mark.timeout(180)
class TestLocalEnumTool:
    async def test_local_enum_runs_the_real_script_and_returns_linpeas_output(
        self, manager, monkeypatch
    ):
        async def _get_manager(project_id, on_stage=None):
            return manager

        monkeypatch.setattr(agent_tools.kali_registry, "get_manager", _get_manager)

        await manager.open_session(
            TARGET_ID, AGENT_RUN_ID, "default", "/bin/bash", user=KALI_USERS.momos
        )

        raw_outputs = []
        tool = create_local_enum_tool(
            PROJECT_ID,
            TARGET_ID,
            AGENT_RUN_ID,
            on_enumeration=lambda d: None,
            mark_tested=lambda: None,
            on_raw_output=lambda output: raw_outputs.append(output),
        )

        result = await _invoke(tool)

        # The real linpeas.sh prints its own banner/section headers before
        # anything else - pinning this (rather than just "non-empty")
        # proves the actual vendored script ran, not merely that SOME
        # command produced SOME output.
        assert len(raw_outputs) == 1
        assert len(raw_outputs[0]) > 500
        assert "linpeas" in raw_outputs[0].lower()
        assert result.content
