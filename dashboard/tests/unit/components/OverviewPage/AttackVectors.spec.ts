import { describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import AttackVectors from "@/components/OverviewPage/AttackVectors.vue";
import type { ResponseAttackVector } from "@/api/types.gen";

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: (key: string) => key }),
}));

function makeVector(overrides: Partial<ResponseAttackVector> = {}): ResponseAttackVector {
  return {
    name: "Default credentials",
    port: 22,
    description: "Try the vendor defaults",
    status: "pending",
    discovered_by_run_id: null,
    assigned_run_id: null,
    result_summary: null,
    linked_vulnerability_id: null,
    id: "vector-1",
    project_id: "project-1",
    target_id: "target-1",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  } as ResponseAttackVector;
}

function mountBoard(vectors: ResponseAttackVector[]) {
  const pinia = createTestingPinia({ stubActions: true });
  return mount(AttackVectors, {
    props: { vectors },
    global: {
      plugins: [pinia],
      mocks: { $t: (key: string) => key },
    },
  });
}

describe("AttackVectors data-driven board", () => {
  it("places each vector's name in the column matching its status", () => {
    const wrapper = mountBoard([
      makeVector({ id: "v1", name: "Pending name", status: "pending" }),
      makeVector({ id: "v2", name: "Vulnerable name", status: "tested_vulnerable" }),
    ]);

    const columns = wrapper.findAll(".board-column");
    expect(columns[0]?.text()).toContain("Pending name");
    expect(columns[0]?.text()).not.toContain("Vulnerable name");
    expect(columns[2]?.text()).toContain("Vulnerable name");
    expect(columns[2]?.text()).not.toContain("Pending name");
  });

  it("emits select-vector with the vector when a card is clicked", async () => {
    const vector = makeVector({ id: "v1", name: "Clickable name" });
    const wrapper = mountBoard([vector]);

    await wrapper.find(".vector-card").trigger("click");

    expect(wrapper.emitted("select-vector")).toEqual([[vector]]);
  });
});
