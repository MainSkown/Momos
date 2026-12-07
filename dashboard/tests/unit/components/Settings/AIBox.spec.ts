import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import AIBox from "@/components/Settings/AIBox.vue";
import { useMomosStore } from "@/store/momos_store";
import type { OllamaModelData } from "@/api/types.gen";

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: (key: string) => key }),
}));

vi.mock("vue3-toastify", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    POSITION: { TOP_CENTER: "top-center" },
  },
}));

vi.mock("@/api", () => ({
  deleteModel: vi.fn().mockResolvedValue({ response: { status: 200 } }),
}));

type Variant = OllamaModelData & { installed: boolean };

function makeVariant(overrides: Partial<Variant> = {}): Variant {
  return {
    family: "qwen2.5",
    name: "qwen2.5:32b",
    base_name: "qwen2.5:32b",
    quantization: "Q4_K_M",
    parameters_size_b: 32.5,
    thinking: false,
    context_window: 32000,
    size_gb: 20.0,
    recommended: null,
    installed: false,
    ...overrides,
  };
}

function mountBox(variants: Variant[], props: Record<string, unknown> = {}) {
  const pinia = createTestingPinia({
    initialState: { momos: { download_queue: [] } },
  });
  const store = useMomosStore(pinia);

  const wrapper = mount(AIBox, {
    props: { variants, ...props },
    global: { plugins: [pinia] },
  });

  return { wrapper, store };
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("AIBox single-variant card (regression - behaves exactly as before grouping)", () => {
  it("renders the one variant's name/size/parameters/context window and install action", async () => {
    const variant = makeVariant({ name: "qwen2.5:32b", installed: false });
    const { wrapper } = mountBox([variant]);

    expect(wrapper.find(".model-name").text()).toBe("qwen2.5:32b");
    expect(wrapper.text()).toContain("32.5B");
    expect(wrapper.text()).toContain("20.0GB");
    expect(wrapper.find(".action-button-add").exists()).toBe(true);
    expect(wrapper.find(".action-button-delete").exists()).toBe(false);
  });

  it("shows the delete action when the one variant is installed", () => {
    const variant = makeVariant({ installed: true });
    const { wrapper } = mountBox([variant]);

    expect(wrapper.find(".action-button-delete").exists()).toBe(true);
    expect(wrapper.find(".action-button-add").exists()).toBe(false);
  });

  it("renders no quantization picker when there's only one variant", () => {
    const { wrapper } = mountBox([makeVariant()]);

    expect(wrapper.findAll(".quant-pill")).toHaveLength(0);
  });

  it("emits select with the single variant's data on click", async () => {
    const variant = makeVariant({ name: "solo:7b" });
    const { wrapper } = mountBox([variant]);

    await wrapper.trigger("click");

    expect(wrapper.emitted("select")).toBeTruthy();
    expect((wrapper.emitted("select")![0]![0] as Variant).name).toBe("solo:7b");
  });
});

describe("AIBox multi-variant quantization picker", () => {
  function threeVariants(): Variant[] {
    return [
      makeVariant({
        name: "qwen2.5:32b",
        quantization: "Q4_K_M",
        size_gb: 20.0,
        installed: true,
      }),
      makeVariant({
        name: "qwen2.5:32b-instruct-q2_K",
        quantization: "Q2_K",
        size_gb: 12.0,
        installed: false,
      }),
      makeVariant({
        name: "qwen2.5:32b-instruct-q8_0",
        quantization: "Q8_0",
        size_gb: 35.0,
        installed: false,
      }),
    ];
  }

  it("renders one picker pill per variant and selects the first (default) variant initially", () => {
    const { wrapper } = mountBox(threeVariants());

    const pills = wrapper.findAll(".quant-pill");
    expect(pills).toHaveLength(3);
    expect(wrapper.find(".model-name").text()).toBe("qwen2.5:32b");
    expect(wrapper.text()).toContain("20.0GB");
    // The default variant (first in the array) is installed, so the
    // delete action shows initially.
    expect(wrapper.find(".action-button-delete").exists()).toBe(true);
  });

  it("switching the picker updates the displayed name/size and the install/delete action to match that variant's own state", async () => {
    const { wrapper } = mountBox(threeVariants());

    const pills = wrapper.findAll(".quant-pill");
    const q2Pill = pills.find((p) => p.text().includes("Q2_K"))!;
    await q2Pill.trigger("click");

    expect(wrapper.find(".model-name").text()).toBe("qwen2.5:32b-instruct-q2_K");
    expect(wrapper.text()).toContain("12.0GB");
    // Q2_K variant isn't installed (unlike the default Q4_K_M one) - the
    // action button must track the selection, not the group.
    expect(wrapper.find(".action-button-add").exists()).toBe(true);
    expect(wrapper.find(".action-button-delete").exists()).toBe(false);
  });

  it("emits select with the currently selected variant, not always the first one", async () => {
    const { wrapper } = mountBox(threeVariants());

    const pills = wrapper.findAll(".quant-pill");
    const q8Pill = pills.find((p) => p.text().includes("Q8_0"))!;
    await q8Pill.trigger("click");

    await wrapper.trigger("click");

    expect(wrapper.emitted("select")).toBeTruthy();
    const emittedVariant = wrapper.emitted("select")![0]![0] as Variant;
    expect(emittedVariant.name).toBe("qwen2.5:32b-instruct-q8_0");
  });

  it("initializes the selected variant from preselectedVariantName when given, instead of always the default", () => {
    const { wrapper } = mountBox(threeVariants(), {
      preselectedVariantName: "qwen2.5:32b-instruct-q8_0",
    });

    expect(wrapper.find(".model-name").text()).toBe("qwen2.5:32b-instruct-q8_0");
  });

  it("calls downloadModel with the currently selected variant's name, not the group's default", async () => {
    const { wrapper, store } = mountBox(threeVariants());

    const pills = wrapper.findAll(".quant-pill");
    const q2Pill = pills.find((p) => p.text().includes("Q2_K"))!;
    await q2Pill.trigger("click");

    await wrapper.find(".action-button").trigger("click");

    expect(store.downloadModel).toHaveBeenCalledWith("qwen2.5:32b-instruct-q2_K");
  });

  it("clicking a picker pill does not also emit select (it only changes the selection)", async () => {
    const { wrapper } = mountBox(threeVariants());

    const pills = wrapper.findAll(".quant-pill");
    const q2Pill = pills.find((p) => p.text().includes("Q2_K"))!;
    await q2Pill.trigger("click");

    expect(wrapper.emitted("select")).toBeFalsy();
  });
});
