import { afterEach, describe, expect, it, vi } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";
import VectorCard from "@/components/OverviewPage/VectorCard.vue";
import type { ResponseAttackVector } from "@/api/types.gen";

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: (key: string) => key }),
}));

const LONG_DESCRIPTION = `${"Enumerate the admin panel and try default credentials. ".repeat(6)}TAIL_MARKER_END`;

function makeVector(overrides: Partial<ResponseAttackVector> = {}): ResponseAttackVector {
  return {
    name: "Default admin credentials",
    port: 8080,
    description: "Try admin/admin on the login form",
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

const mounted: VueWrapper[] = [];

function mountCard(props: Partial<{ vector: ResponseAttackVector; critical: boolean; clickable: boolean }> = {}) {
  const wrapper = mount(VectorCard, {
    props: { vector: makeVector(), ...props },
    attachTo: document.body,
  });
  mounted.push(wrapper);
  return wrapper;
}

// The tooltip box is teleported to <body>, so hover content is read from the document, not the wrapper.
async function hoverCard(wrapper: VueWrapper) {
  await wrapper.find(".tooltip").trigger("mouseenter");
  return document.body.querySelector(".tooltip-text")?.textContent ?? "";
}

afterEach(() => {
  mounted.splice(0).forEach((wrapper) => wrapper.unmount());
  document.body.innerHTML = "";
});

describe("VectorCard card face", () => {
  it("shows only the name on the card, not the description or port", () => {
    const wrapper = mountCard();

    expect(wrapper.find(".vector-name").text()).toBe("Default admin credentials");
    expect(wrapper.text()).not.toContain("Try admin/admin");
    expect(wrapper.text()).not.toContain("8080");
  });

  it("shows the reported icon only when linked_vulnerability_id is set", () => {
    expect(mountCard().find(".vector-reported-icon").exists()).toBe(false);

    const reported = mountCard({
      vector: makeVector({ linked_vulnerability_id: "vuln-1" }),
    });
    expect(reported.find(".vector-reported-icon").exists()).toBe(true);
  });

  it("applies severity-critical only when critical is set", () => {
    expect(mountCard().find(".vector-card").classes()).not.toContain("severity-critical");
    expect(mountCard({ critical: true }).find(".vector-card").classes()).toContain("severity-critical");
  });

  it("applies vector-card-clickable only when clickable is set", () => {
    expect(mountCard().find(".vector-card").classes()).not.toContain("vector-card-clickable");
    expect(mountCard({ clickable: true }).find(".vector-card").classes()).toContain("vector-card-clickable");
  });
});

describe("VectorCard hover tooltip", () => {
  it("shows the name, port and the full description on hover", async () => {
    const wrapper = mountCard({ vector: makeVector({ description: LONG_DESCRIPTION }) });

    const tooltip = await hoverCard(wrapper);

    expect(tooltip).toContain("Default admin credentials");
    expect(tooltip).toContain("attack_vectors.tooltip_port");
    expect(tooltip).toContain("8080");
    expect(tooltip).toContain("attack_vectors.tooltip_description");
    expect(tooltip).toContain("TAIL_MARKER_END");
  });

  it("omits the port row when port is null", async () => {
    const wrapper = mountCard({ vector: makeVector({ port: null }) });

    const tooltip = await hoverCard(wrapper);

    expect(tooltip).toContain("Try admin/admin");
    expect(tooltip).not.toContain("attack_vectors.tooltip_port");
  });

  it("omits the port row when port is undefined", async () => {
    const vector = makeVector();
    delete (vector as Partial<ResponseAttackVector>).port;
    const wrapper = mountCard({ vector });

    const tooltip = await hoverCard(wrapper);

    expect(tooltip).toContain("Try admin/admin");
    expect(tooltip).not.toContain("attack_vectors.tooltip_port");
  });
});
