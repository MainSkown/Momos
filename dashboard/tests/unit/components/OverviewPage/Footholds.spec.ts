import { beforeEach, describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import Footholds from "@/components/OverviewPage/Footholds.vue";
import { useMomosStore } from "@/store/momos_store";
import type { ResponseFoothold, ResponseFootholdAttackVector } from "@/api/types.gen";

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: (key: string) => key }),
}));

vi.mock("@/api", () => ({
  getTargetFootholds: vi.fn(),
  getFootholdAttackVectors: vi.fn(),
}));

vi.mock("@/websockets/websocket_client", () => {
  const add_hook = vi.fn(() => ({ delete: vi.fn() }));
  return {
    useWebSocketClient: () => ({ add_hook }),
  };
});

import { getFootholdAttackVectors } from "@/api";

function makeFoothold(overrides: Partial<ResponseFoothold> = {}): ResponseFoothold {
  return {
    host: "10.0.0.5",
    protocol: "ssh",
    username: "admin",
    scouted: false,
    reachable: true,
    unreachable_reason: null,
    discovered_by_run_id: null,
    test_session_id: null,
    id: "foothold-1",
    project_id: "project-1",
    target_id: "target-1",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeVector(
  overrides: Partial<ResponseFootholdAttackVector> = {},
): ResponseFootholdAttackVector {
  return {
    name: "Default credentials",
    port: 22,
    description: "Try default creds",
    status: "pending",
    discovered_by_run_id: null,
    assigned_run_id: null,
    result_summary: null,
    linked_vulnerability_id: null,
    id: "vector-1",
    foothold_id: "foothold-1",
    project_id: "project-1",
    target_id: "target-1",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

describe("Footholds", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("renders one card per foothold with host/protocol/username/reachable/scouted", () => {
    const footholds = [
      makeFoothold({
        id: "f1",
        username: "root",
        host: "10.0.0.1",
        protocol: "ssh",
        reachable: true,
        scouted: true,
      }),
      makeFoothold({
        id: "f2",
        username: "guest",
        host: "10.0.0.2",
        protocol: "ftp",
        reachable: true,
        scouted: false,
      }),
    ];
    const wrapper = mount(Footholds, { props: { footholds } });

    expect(wrapper.text()).toContain("root@10.0.0.1 (ssh)");
    expect(wrapper.text()).toContain("guest@10.0.0.2 (ftp)");
    expect(wrapper.text()).toContain("footholds.reachable");
    expect(wrapper.text()).toContain("footholds.scouted");
    expect(wrapper.text()).toContain("footholds.not_scouted");
  });

  it("never renders the word password or any password-shaped value", () => {
    const footholds = [makeFoothold()];
    const wrapper = mount(Footholds, { props: { footholds } });
    expect(wrapper.text().toLowerCase()).not.toContain("password");
  });

  it("shows unreachable_reason and de-emphasized styling for an unreachable foothold", () => {
    const footholds = [
      makeFoothold({ reachable: false, unreachable_reason: "Connection refused" }),
    ];
    const wrapper = mount(Footholds, { props: { footholds } });

    expect(wrapper.text()).toContain("Connection refused");
    expect(wrapper.text()).toContain("footholds.unreachable");
    expect(wrapper.find(".foothold-unreachable").exists()).toBe(true);
  });

  it("expands a foothold card to show its attack vector sub-list, fetched lazily", async () => {
    const footholds = [makeFoothold({ id: "f1" })];
    const vectors = [makeVector({ id: "v1", foothold_id: "f1", name: "Sub vector name" })];
    vi.mocked(getFootholdAttackVectors).mockResolvedValue({
      data: vectors,
      error: undefined,
    } as never);

    const wrapper = mount(Footholds, { props: { footholds } });

    expect(wrapper.text()).not.toContain("Sub vector name");

    await wrapper.find(".foothold-header").trigger("click");
    await flushPromises();

    expect(getFootholdAttackVectors).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain("Sub vector name");
  });

  it("does not refetch the sub-list on collapse + re-expand", async () => {
    const footholds = [makeFoothold({ id: "f1" })];
    const vectors = [makeVector({ id: "v1", foothold_id: "f1" })];
    vi.mocked(getFootholdAttackVectors).mockResolvedValue({
      data: vectors,
      error: undefined,
    } as never);

    const wrapper = mount(Footholds, { props: { footholds } });
    const header = wrapper.find(".foothold-header");

    await header.trigger("click");
    await flushPromises();
    await header.trigger("click");
    await header.trigger("click");
    await flushPromises();

    expect(getFootholdAttackVectors).toHaveBeenCalledTimes(1);
  });

  it("shows empty state when footholds prop is an empty array", () => {
    const wrapper = mount(Footholds, { props: { footholds: [] } });
    expect(wrapper.text()).toContain("footholds.no_footholds_opened");
  });

  it("shows empty state when mounted with no footholds prop and no running target", () => {
    useMomosStore();
    const wrapper = mount(Footholds, {});
    expect(wrapper.text()).toContain("footholds.no_footholds_opened");
  });

  it("gives a tested_vulnerable sub-vector severity-critical styling and shows the reported icon", async () => {
    const footholds = [makeFoothold({ id: "f1" })];
    const vectors = [
      makeVector({
        id: "v1",
        status: "tested_vulnerable",
        linked_vulnerability_id: "vuln-1",
        description: "Critical thing",
      }),
    ];
    vi.mocked(getFootholdAttackVectors).mockResolvedValue({
      data: vectors,
      error: undefined,
    } as never);

    const wrapper = mount(Footholds, { props: { footholds } });
    await wrapper.find(".foothold-header").trigger("click");
    await flushPromises();

    const vectorCard = wrapper.find(".vector-card");
    expect(vectorCard.classes()).toContain("severity-critical");
    expect(wrapper.find(".vector-reported-icon").exists()).toBe(true);
  });
});
