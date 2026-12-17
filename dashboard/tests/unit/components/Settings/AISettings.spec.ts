import { beforeEach, describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import AISettings from "@/components/Settings/AISettings.vue";
import { useMomosStore } from "@/store/momos_store";
import type { OllamaConnectionPublic, OllamaModelData } from "@/api/types.gen";

const translations: Record<string, string> = {
  "models.no_search_results": "No models match your search.",
  "models.all_models": "All models",
  "models.installed": "Installed",
  "models.recommended_agent": "Recommended — Agent",
  "models.recommended_parsing": "Recommended — Parsing",
};

function fakeT(key: string, params?: Record<string, unknown>): string {
  let message = translations[key] ?? key;
  if (params) {
    for (const [paramKey, value] of Object.entries(params)) {
      message = message.replace(`{${paramKey}}`, String(value));
    }
  }
  return message;
}

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: fakeT }),
}));

vi.mock("@/components/tools", () => ({
  aiModelsManager: {
    downloadable_models: { value: [] as OllamaModelData[] },
    installed_models: { value: [] as OllamaModelData[] },
    initialize: vi.fn().mockResolvedValue(undefined),
    refreshInstalledModels: vi.fn().mockResolvedValue(undefined),
  },
}));

import { aiModelsManager } from "@/components/tools";

const AIBoxStub = {
  name: "AIBoxStub",
  // AIBox now derives its own install state per-variant from
  // variants[i].installed (each merged row already carries its own exact
  // install state) instead of taking a separate group-level `installed`
  // prop - see AIBox.vue's selectedVariant.
  props: ["variants", "selected"],
  template: `<div
    class="ai-box-stub"
    :data-name="variants[0].name"
    :data-family="variants[0].family"
    :data-installed="variants[0].installed"
    :data-selected="selected"
    :data-recommended="variants[0].recommended ?? ''"
    :data-variant-count="variants.length"
    :data-variant-names="variants.map((v) => v.name).join(',')"
  ></div>`,
};

const AddModelDialogStub = {
  name: "AddModelDialogStub",
  props: ["visible"],
  template: `<div class="add-model-dialog-stub" :data-visible="visible"></div>`,
};

function makeModel(overrides: Partial<OllamaModelData> = {}): OllamaModelData {
  return {
    family: "llama",
    name: "llama3:8b",
    parameters_size_b: 8,
    thinking: false,
    context_window: 8000,
    size_gb: 4.5,
    recommended: null,
    ...overrides,
  };
}

function makeConnection(overrides: Partial<OllamaConnectionPublic> = {}): OllamaConnectionPublic {
  return {
    mode: "local",
    remote_url: "",
    has_remote_api_key: false,
    ...overrides,
  };
}

function mountComponent(
  ollamaConnection: OllamaConnectionPublic | null = makeConnection(),
  props: Record<string, unknown> = {},
) {
  const pinia = createTestingPinia({
    initialState: {
      momos: { ollama_connection: ollamaConnection },
    },
  });
  const store = useMomosStore(pinia);

  const wrapper = mount(AISettings, {
    props,
    global: {
      plugins: [pinia],
      mocks: { $t: fakeT },
      stubs: { AIBox: AIBoxStub, ConnectionSettings: true, AddModelDialog: AddModelDialogStub },
    },
  });

  return { wrapper, store };
}

function cardsByName(wrapper: ReturnType<typeof mountComponent>["wrapper"], name: string) {
  return wrapper.findAll(".ai-box-stub").filter((c) => c.attributes("data-name") === name);
}

function clickFilter(wrapper: ReturnType<typeof mountComponent>["wrapper"], filterId: string) {
  return wrapper.find(`[data-filter-id="${filterId}"]`).trigger("click");
}

beforeEach(() => {
  aiModelsManager.downloadable_models.value = [];
  aiModelsManager.installed_models.value = [];
  vi.mocked(aiModelsManager.initialize).mockClear();
  vi.mocked(aiModelsManager.refreshInstalledModels).mockClear();
});

describe("AISettings merged model list", () => {
  it("renders exactly one card for a model present in both lists, keeping installed:true and its recommended tag", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "agentmodel:7b", family: "qwen", recommended: "agent" }),
    ];
    aiModelsManager.installed_models.value = [
      makeModel({ name: "agentmodel:7b", family: "qwen", recommended: null }),
    ];

    const { wrapper } = mountComponent();
    await flushPromises();

    const allCards = cardsByName(wrapper, "agentmodel:7b");
    expect(allCards).toHaveLength(1);
    expect(allCards[0]!.attributes("data-installed")).toBe("true");
    expect(allCards[0]!.attributes("data-recommended")).toBe("agent");

    await clickFilter(wrapper, "family:qwen");
    const familyCards = cardsByName(wrapper, "agentmodel:7b");
    expect(familyCards).toHaveLength(1);
    expect(familyCards[0]!.attributes("data-installed")).toBe("true");
    expect(familyCards[0]!.attributes("data-recommended")).toBe("agent");
  });

  it("still shows a model that only exists in installed_models, under All models and its own family filter", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "catalog-model:3b", family: "mistral" }),
    ];
    aiModelsManager.installed_models.value = [
      makeModel({ name: "manually-pulled:1b", family: "custom-family", recommended: null }),
    ];

    const { wrapper } = mountComponent();
    await flushPromises();

    expect(cardsByName(wrapper, "manually-pulled:1b")).toHaveLength(1);

    await clickFilter(wrapper, "family:custom-family");
    expect(cardsByName(wrapper, "manually-pulled:1b")).toHaveLength(1);
    expect(cardsByName(wrapper, "catalog-model:3b")).toHaveLength(0);
  });
});

describe("AISettings sidebar filters", () => {
  it("filters the grid to the selected bucket and computes counts from the merged list", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "shared:8b", family: "A", recommended: "agent" }),
      makeModel({ name: "catalog-only:2b", family: "B", recommended: "parsing" }),
    ];
    aiModelsManager.installed_models.value = [
      makeModel({ name: "shared:8b", family: "A", recommended: null }),
      makeModel({ name: "installed-only:1b", family: "C", recommended: null }),
    ];

    const { wrapper } = mountComponent();
    await flushPromises();

    expect(wrapper.find('[data-filter-id="all"]').text()).toContain("3");
    expect(wrapper.find('[data-filter-id="installed"]').text()).toContain("2");
    expect(wrapper.find('[data-filter-id="family:A"]').text()).toContain("1");
    expect(wrapper.find('[data-filter-id="family:B"]').text()).toContain("1");
    expect(wrapper.find('[data-filter-id="family:C"]').text()).toContain("1");

    await clickFilter(wrapper, "installed");

    const visibleNames = wrapper
      .findAll(".ai-box-stub")
      .map((c) => c.attributes("data-name"));
    expect(visibleNames.sort()).toEqual(["installed-only:1b", "shared:8b"]);
  });
});

describe("AISettings search", () => {
  it("narrows the active filter by name and shows the empty-results message when nothing matches", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "alpha-model:7b", family: "A" }),
    ];
    aiModelsManager.installed_models.value = [
      makeModel({ name: "alpha-model:7b", family: "A" }),
      makeModel({ name: "beta-model:7b", family: "A" }),
    ];

    const { wrapper } = mountComponent();
    await flushPromises();

    await clickFilter(wrapper, "installed");
    const searchInput = wrapper.find(".ai-settings-search-input");

    await searchInput.setValue("alpha");
    expect(cardsByName(wrapper, "alpha-model:7b")).toHaveLength(1);
    expect(cardsByName(wrapper, "beta-model:7b")).toHaveLength(0);

    await searchInput.setValue("nonexistent");
    expect(wrapper.findAll(".ai-box-stub")).toHaveLength(0);
    expect(wrapper.find(".ai-settings-empty").text()).toBe("No models match your search.");
  });
});

describe("AISettings embedded ConnectionSettings", () => {
  it("renders ConnectionSettings as a child when not selectable (standalone Settings usage)", async () => {
    const { wrapper } = mountComponent();
    await flushPromises();

    expect(wrapper.find("connection-settings-stub").exists()).toBe(true);
  });

  it("does not render ConnectionSettings when selectable (ModelPickerDialog usage)", async () => {
    const { wrapper } = mountComponent(makeConnection(), { selectable: true });
    await flushPromises();

    expect(wrapper.find("connection-settings-stub").exists()).toBe(false);
  });
});

describe("AISettings AIBox contract", () => {
  it("passes AIBox a variants array (plus selected) instead of a single model/installed pair", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "contract-model:7b", family: "A" }),
    ];
    aiModelsManager.installed_models.value = [];

    const { wrapper } = mountComponent();
    await flushPromises();

    const card = wrapper.findComponent(AIBoxStub);
    expect(Object.keys(card.props()).sort()).toEqual(["selected", "variants"]);
    expect(card.props("selected")).toBe(false);
    const variants = card.props("variants") as (OllamaModelData & { installed: boolean })[];
    expect(variants).toHaveLength(1);
    expect(variants[0]!.name).toBe("contract-model:7b");
    expect(variants[0]!.installed).toBe(false);
  });
});

describe("AISettings quantization-variant grouping", () => {
  it("renders exactly one card for multiple rows sharing a base_name, with every variant in its variants prop", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({
        name: "qwen2.5:32b",
        base_name: "qwen2.5:32b",
        quantization: "Q4_K_M",
        family: "qwen2.5",
      }),
      makeModel({
        name: "qwen2.5:32b-instruct-q2_K",
        base_name: "qwen2.5:32b",
        quantization: "Q2_K",
        family: "qwen2.5",
        size_gb: 12.0,
      }),
      makeModel({
        name: "qwen2.5:32b-instruct-q8_0",
        base_name: "qwen2.5:32b",
        quantization: "Q8_0",
        family: "qwen2.5",
        size_gb: 35.0,
      }),
    ];
    aiModelsManager.installed_models.value = [];

    const { wrapper } = mountComponent();
    await flushPromises();

    const cards = wrapper.findAll(".ai-box-stub");
    expect(cards).toHaveLength(1);
    const variantNames = cards[0]!.attributes("data-variant-names")!.split(",");
    expect(variantNames.sort()).toEqual(
      ["qwen2.5:32b", "qwen2.5:32b-instruct-q2_K", "qwen2.5:32b-instruct-q8_0"].sort(),
    );
  });

  it("sorts a group's variants with the default (unlabeled/Q4_K_M) variant first", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({
        name: "qwen2.5:32b-instruct-q2_K",
        base_name: "qwen2.5:32b",
        quantization: "Q2_K",
        family: "qwen2.5",
        size_gb: 12.0,
      }),
      makeModel({
        name: "qwen2.5:32b",
        base_name: "qwen2.5:32b",
        quantization: null,
        family: "qwen2.5",
        size_gb: 20.0,
      }),
    ];
    aiModelsManager.installed_models.value = [];

    const { wrapper } = mountComponent();
    await flushPromises();

    const card = wrapper.find(".ai-box-stub");
    expect(card.attributes("data-variant-names")).toBe("qwen2.5:32b,qwen2.5:32b-instruct-q2_K");
  });

  it("counts sidebar filters by group, not by underlying catalogue row", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "qwen2.5:32b", base_name: "qwen2.5:32b", family: "qwen2.5" }),
      makeModel({
        name: "qwen2.5:32b-instruct-q2_K",
        base_name: "qwen2.5:32b",
        family: "qwen2.5",
      }),
      makeModel({ name: "other:7b", family: "other" }),
    ];
    aiModelsManager.installed_models.value = [];

    const { wrapper } = mountComponent();
    await flushPromises();

    // 2 groups (qwen2.5:32b's group + other:7b), not 3 rows - this is the
    // regression this test exists to protect: reverting the count source
    // back to the raw merged-row list must make this assertion fail.
    expect(wrapper.find('[data-filter-id="all"]').text()).toContain("2");
    expect(wrapper.find('[data-filter-id="family:qwen2.5"]').text()).toContain("1");
    expect(wrapper.findAll(".ai-box-stub")).toHaveLength(2);
  });

  it("surfaces a group when the search query only matches a non-default variant's name", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "qwen2.5:32b", base_name: "qwen2.5:32b", family: "qwen2.5" }),
      makeModel({
        name: "qwen2.5:32b-instruct-q2_K",
        base_name: "qwen2.5:32b",
        family: "qwen2.5",
      }),
    ];
    aiModelsManager.installed_models.value = [];

    const { wrapper } = mountComponent();
    await flushPromises();

    await wrapper.find(".ai-settings-search-input").setValue("q2_k");

    expect(wrapper.findAll(".ai-box-stub")).toHaveLength(1);
  });

  it("renders a model with no siblings as a single-variant group, unchanged from before grouping existed", async () => {
    aiModelsManager.downloadable_models.value = [
      makeModel({ name: "solo-model:7b", family: "A" }),
    ];
    aiModelsManager.installed_models.value = [];

    const { wrapper } = mountComponent();
    await flushPromises();

    const cards = wrapper.findAll(".ai-box-stub");
    expect(cards).toHaveLength(1);
    expect(cards[0]!.attributes("data-variant-count")).toBe("1");
  });
});

describe("AISettings add model", () => {
  it("shows the Add model button beside the search when not selectable and opens the dialog on click", async () => {
    const { wrapper } = mountComponent();
    await flushPromises();

    expect(wrapper.find(".add-model-dialog-stub").attributes("data-visible")).toBe("false");

    await wrapper.find(".ai-settings-add-model").trigger("click");

    expect(wrapper.find(".add-model-dialog-stub").attributes("data-visible")).toBe("true");
  });

  it("hides the Add model button and dialog when selectable (ModelPickerDialog usage)", async () => {
    const { wrapper } = mountComponent(makeConnection(), { selectable: true });
    await flushPromises();

    expect(wrapper.find(".ai-settings-add-model").exists()).toBe(false);
    expect(wrapper.find(".add-model-dialog-stub").exists()).toBe(false);
  });

  // An uncatalogued model has no AIBox while it downloads, so AIBox's own
  // download-finished event can never fire for it.
  it("refreshes installed models when a queued download leaves the queue", async () => {
    const { wrapper, store } = mountComponent();
    await flushPromises();
    store.download_queue = [
      { model_name: "custom:1b", last_progress: null, download_start: 0, last_update_time: null, status: "queued" },
    ];
    await flushPromises();
    vi.mocked(aiModelsManager.refreshInstalledModels).mockClear();

    store.download_queue = [];
    await flushPromises();

    expect(aiModelsManager.refreshInstalledModels).toHaveBeenCalledTimes(1);
    wrapper.unmount();
  });
});
