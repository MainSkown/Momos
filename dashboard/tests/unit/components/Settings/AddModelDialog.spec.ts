import { beforeEach, describe, expect, it, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import AddModelDialog from "@/components/Settings/AddModelDialog.vue";
import { useMomosStore } from "@/store/momos_store";
import type { LocalWeightsList } from "@/api/types.gen";

function fakeT(key: string, params?: Record<string, unknown>): string {
  return params ? `${key}::${JSON.stringify(params)}` : key;
}

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: fakeT }),
}));

vi.mock("@/api", () => ({
  getLocalWeights: vi.fn(),
}));

import { getLocalWeights } from "@/api";

function weightsResponse(overrides: Partial<LocalWeightsList> = {}) {
  return {
    data: {
      directory: "/models",
      files: [
        { filename: "my model.Q4.gguf", size_gb: 4.456 },
        { filename: "other.gguf", size_gb: 12 },
      ],
      ...overrides,
    },
    error: undefined,
  };
}

function mountDialog(visible = true) {
  const pinia = createTestingPinia();
  const store = useMomosStore(pinia);
  vi.mocked(store.downloadModel).mockResolvedValue("llama3.3:70b");
  vi.mocked(store.importModel).mockResolvedValue("my-model.Q4");

  const wrapper = mount(AddModelDialog, {
    props: {
      visible,
      "onUpdate:visible": (value: boolean) => wrapper.setProps({ visible: value }),
    },
    // Dialog.vue teleports to document.body; stubbing keeps the content in the wrapper.
    global: { plugins: [pinia], stubs: { teleport: true } },
  });

  return { wrapper, store };
}

type Wrapper = ReturnType<typeof mountDialog>["wrapper"];

const pullButton = (w: Wrapper) => w.find(".add-model-pull");
const importButton = (w: Wrapper) => w.find(".add-model-import");
const fileRows = (w: Wrapper) => w.findAll(".add-model-file");

async function openLocalTab(wrapper: Wrapper) {
  await wrapper.find('[data-tab="local"]').trigger("click");
  await flushPromises();
}

async function selectFile(wrapper: Wrapper, index: number) {
  await fileRows(wrapper)[index]!.trigger("click");
}

beforeEach(() => {
  vi.mocked(getLocalWeights).mockReset();
  vi.mocked(getLocalWeights).mockResolvedValue(weightsResponse() as never);
});

describe("AddModelDialog - From Ollama tab", () => {
  it("disables Pull for an empty or whitespace-only name and enables it for a real name", async () => {
    const { wrapper } = mountDialog();
    const input = wrapper.find(".add-model-pull-input");

    expect(pullButton(wrapper).attributes("disabled")).toBeDefined();
    await input.setValue("   ");
    expect(pullButton(wrapper).attributes("disabled")).toBeDefined();
    await input.setValue("llama3.3:70b");
    expect(pullButton(wrapper).attributes("disabled")).toBeUndefined();
  });

  it("pulls with the trimmed name, emits queued with the returned name and closes", async () => {
    const { wrapper, store } = mountDialog();
    await wrapper.find(".add-model-pull-input").setValue("  llama3.3:70b  ");

    await pullButton(wrapper).trigger("click");
    await flushPromises();

    expect(store.downloadModel).toHaveBeenCalledWith("llama3.3:70b");
    expect(wrapper.emitted("queued")).toEqual([["llama3.3:70b"]]);
    expect(wrapper.emitted("update:visible")!.at(-1)).toEqual([false]);
  });

  it("disables Pull while the request is in flight", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.downloadModel).mockReturnValue(new Promise(() => {}));
    await wrapper.find(".add-model-pull-input").setValue("llama3.3:70b");

    await pullButton(wrapper).trigger("click");

    expect(pullButton(wrapper).attributes("disabled")).toBeDefined();
  });

  it("labels Pull as pulling and marks it busy while the request is in flight", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.downloadModel).mockReturnValue(new Promise(() => {}));
    await wrapper.find(".add-model-pull-input").setValue("llama3.3:70b");

    await pullButton(wrapper).trigger("click");

    expect(pullButton(wrapper).text()).toBe("models.add_pulling");
    expect(pullButton(wrapper).attributes("aria-busy")).toBe("true");
  });

  it("keeps Import's label idle while a pull started on the other tab is in flight", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.downloadModel).mockReturnValue(new Promise(() => {}));
    await wrapper.find(".add-model-pull-input").setValue("llama3.3:70b");
    await pullButton(wrapper).trigger("click");

    await openLocalTab(wrapper);

    expect(importButton(wrapper).text()).toBe("models.add_import");
    expect(importButton(wrapper).attributes("aria-busy")).toBeUndefined();
  });

  it("shows the server's reason inline and stays open when the pull is rejected", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.downloadModel).mockRejectedValue(new Error("already downloading"));
    await wrapper.find(".add-model-pull-input").setValue("llama3.3:70b");

    await pullButton(wrapper).trigger("click");
    await flushPromises();

    expect(wrapper.find(".add-model-error").text()).toBe("already downloading");
    expect(wrapper.find(".add-model-error").classes()).toContain("text-red");
    expect(wrapper.emitted("queued")).toBeUndefined();
    expect(wrapper.emitted("update:visible")).toBeUndefined();
    expect(pullButton(wrapper).attributes("disabled")).toBeUndefined();
    expect(pullButton(wrapper).text()).toBe("models.add_pull");
    expect(pullButton(wrapper).attributes("aria-busy")).toBeUndefined();
  });

  it("clears the error when the name is edited", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.downloadModel).mockRejectedValue(new Error("boom"));
    const input = wrapper.find(".add-model-pull-input");
    await input.setValue("x");
    await pullButton(wrapper).trigger("click");
    await flushPromises();
    expect(wrapper.find(".add-model-error").exists()).toBe(true);

    await input.setValue("xy");

    expect(wrapper.find(".add-model-error").exists()).toBe(false);
  });

  it("links to the Ollama library with a safe target and rel", () => {
    const { wrapper } = mountDialog();
    const link = wrapper.find(".add-model-library-link");

    expect(link.attributes("href")).toBe("https://ollama.com/library");
    expect(link.attributes("target")).toBe("_blank");
    expect(link.attributes("rel")).toBe("noopener noreferrer");
  });
});

describe("AddModelDialog - From local file tab", () => {
  it("does not fetch weights until the local tab is shown, then fetches once", async () => {
    const { wrapper } = mountDialog();
    expect(getLocalWeights).not.toHaveBeenCalled();

    await openLocalTab(wrapper);
    await wrapper.find('[data-tab="ollama"]').trigger("click");
    await openLocalTab(wrapper);

    expect(getLocalWeights).toHaveBeenCalledTimes(1);
    expect(wrapper.find('[data-tab="local"]').classes()).toContain("is-active");
  });

  it("explains the empty state and names the reported directory and the host folder", async () => {
    vi.mocked(getLocalWeights).mockResolvedValue(
      weightsResponse({ directory: "/srv/weights", files: [] }) as never,
    );
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    const empty = wrapper.find(".add-model-empty");
    expect(empty.exists()).toBe(true);
    expect(empty.text()).toContain("/srv/weights");
    expect(fileRows(wrapper)).toHaveLength(0);
    expect(wrapper.find(".add-model-import-input").exists()).toBe(false);
    expect(importButton(wrapper).exists()).toBe(false);
  });

  it("renders each file with its name (also as title) and its size with one decimal", async () => {
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    const rows = fileRows(wrapper);
    expect(rows).toHaveLength(2);
    expect(rows[0]!.text()).toContain("my model.Q4.gguf");
    expect(rows[0]!.text()).toContain("4.5");
    expect(rows[0]!.find(".add-model-file-name").attributes("title")).toBe("my model.Q4.gguf");
    expect(rows[1]!.text()).toContain("12.0");
    expect(wrapper.find(".add-model-import-input").exists()).toBe(true);
    expect(importButton(wrapper).exists()).toBe(true);
  });

  it("hides the import form while the file list is still loading", async () => {
    vi.mocked(getLocalWeights).mockReturnValue(new Promise(() => {}) as never);
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    expect(wrapper.text()).toContain("models.add_local_loading");
    expect(wrapper.find(".add-model-import-input").exists()).toBe(false);
    expect(importButton(wrapper).exists()).toBe(false);
  });

  it("selecting a file prefills the name without .gguf and with spaces dashed, and enables Import", async () => {
    const { wrapper } = mountDialog();
    await openLocalTab(wrapper);
    expect(importButton(wrapper).attributes("disabled")).toBeDefined();

    await selectFile(wrapper, 0);

    expect((wrapper.find(".add-model-import-input").element as HTMLInputElement).value).toBe(
      "my-model.Q4",
    );
    expect(fileRows(wrapper)[0]!.classes()).toContain("is-active");
    expect(importButton(wrapper).attributes("disabled")).toBeUndefined();
  });

  it("keeps Import disabled when the name is blanked out", async () => {
    const { wrapper } = mountDialog();
    await openLocalTab(wrapper);
    await selectFile(wrapper, 1);

    await wrapper.find(".add-model-import-input").setValue("  ");

    expect(importButton(wrapper).attributes("disabled")).toBeDefined();
  });

  it("imports with the trimmed name and the selected filename, emits queued and closes", async () => {
    const { wrapper, store } = mountDialog();
    await openLocalTab(wrapper);
    await selectFile(wrapper, 0);
    await wrapper.find(".add-model-import-input").setValue("  custom  ");

    await importButton(wrapper).trigger("click");
    await flushPromises();

    expect(store.importModel).toHaveBeenCalledWith("custom", "my model.Q4.gguf");
    expect(wrapper.emitted("queued")).toEqual([["my-model.Q4"]]);
    expect(wrapper.emitted("update:visible")!.at(-1)).toEqual([false]);
  });

  it("labels Import as importing and marks it busy while the request is in flight", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.importModel).mockReturnValue(new Promise(() => {}));
    await openLocalTab(wrapper);
    await selectFile(wrapper, 0);

    await importButton(wrapper).trigger("click");

    expect(importButton(wrapper).text()).toBe("models.add_importing");
    expect(importButton(wrapper).attributes("aria-busy")).toBe("true");
  });

  it("shows a rejected import's reason inline and stays open", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.importModel).mockRejectedValue(new Error("model already exists"));
    await openLocalTab(wrapper);
    await selectFile(wrapper, 0);

    await importButton(wrapper).trigger("click");
    await flushPromises();

    expect(wrapper.find(".add-model-error").text()).toBe("model already exists");
    expect(wrapper.emitted("queued")).toBeUndefined();
    expect(wrapper.emitted("update:visible")).toBeUndefined();
    expect(importButton(wrapper).text()).toBe("models.add_import");
    expect(importButton(wrapper).attributes("aria-busy")).toBeUndefined();
  });

  it("clears an error when switching tabs", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.importModel).mockRejectedValue(new Error("nope"));
    await openLocalTab(wrapper);
    await selectFile(wrapper, 0);
    await importButton(wrapper).trigger("click");
    await flushPromises();
    expect(wrapper.find(".add-model-error").exists()).toBe(true);

    await wrapper.find('[data-tab="ollama"]').trigger("click");

    expect(wrapper.find(".add-model-error").exists()).toBe(false);
  });

  it("clears an import error when the name is edited", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.importModel).mockRejectedValue(new Error("nope"));
    await openLocalTab(wrapper);
    await selectFile(wrapper, 0);
    await importButton(wrapper).trigger("click");
    await flushPromises();
    expect(wrapper.find(".add-model-error").exists()).toBe(true);

    await wrapper.find(".add-model-import-input").setValue("renamed");

    expect(wrapper.find(".add-model-error").exists()).toBe(false);
  });

  it("shows a load error with a retry that refetches the list", async () => {
    vi.mocked(getLocalWeights).mockResolvedValueOnce({ data: undefined, error: { detail: "x" } } as never);
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    expect(wrapper.find(".add-model-load-error").exists()).toBe(true);
    expect(fileRows(wrapper)).toHaveLength(0);
    expect(wrapper.find(".add-model-import-input").exists()).toBe(false);
    expect(importButton(wrapper).exists()).toBe(false);

    await wrapper.find(".add-model-retry").trigger("click");
    await flushPromises();

    expect(getLocalWeights).toHaveBeenCalledTimes(2);
    expect(wrapper.find(".add-model-load-error").exists()).toBe(false);
    expect(fileRows(wrapper)).toHaveLength(2);
  });

  it("hides the import form when a refresh fails after files were already listed", async () => {
    const { wrapper } = mountDialog();
    await openLocalTab(wrapper);
    expect(wrapper.find(".add-model-import-input").exists()).toBe(true);
    vi.mocked(getLocalWeights).mockResolvedValueOnce({ data: undefined, error: { detail: "x" } } as never);

    await wrapper.find(".add-model-refresh").trigger("click");
    await flushPromises();

    expect(wrapper.find(".add-model-load-error").exists()).toBe(true);
    expect(wrapper.find(".add-model-import-input").exists()).toBe(false);
    expect(importButton(wrapper).exists()).toBe(false);
  });

  it("hides the import form while a refresh of an already-listed folder is in flight", async () => {
    const { wrapper } = mountDialog();
    await openLocalTab(wrapper);
    vi.mocked(getLocalWeights).mockReturnValueOnce(new Promise(() => {}) as never);

    await wrapper.find(".add-model-refresh").trigger("click");

    expect(wrapper.find(".add-model-import-input").exists()).toBe(false);
    expect(importButton(wrapper).exists()).toBe(false);
  });

  it("uses a folder-less heading while the folder is unknown instead of an empty 'Files in'", async () => {
    vi.mocked(getLocalWeights).mockResolvedValueOnce({ data: undefined, error: { detail: "x" } } as never);
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    const heading = wrapper.find(".add-model-files-header").text();
    expect(heading).toContain("models.add_local_files_heading");
    expect(heading).not.toContain("models.add_local_files_label");
  });

  it("names the reported folder in the heading once the list has loaded", async () => {
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    expect(wrapper.find(".add-model-files-header").text()).toContain("models.add_local_files_label");
  });

  it("treats a thrown request as a load error too", async () => {
    vi.mocked(getLocalWeights).mockRejectedValueOnce(new Error("network"));
    const { wrapper } = mountDialog();

    await openLocalTab(wrapper);

    expect(wrapper.find(".add-model-load-error").exists()).toBe(true);
  });

  it("refetches via the refresh button", async () => {
    const { wrapper } = mountDialog();
    await openLocalTab(wrapper);

    await wrapper.find(".add-model-refresh").trigger("click");
    await flushPromises();

    expect(getLocalWeights).toHaveBeenCalledTimes(2);
  });
});

describe("AddModelDialog - re-opening", () => {
  it("resets inputs, selection, tab and error each time it is re-opened", async () => {
    const { wrapper, store } = mountDialog();
    vi.mocked(store.importModel).mockRejectedValue(new Error("nope"));
    await wrapper.find(".add-model-pull-input").setValue("typed");
    await openLocalTab(wrapper);
    await selectFile(wrapper, 0);
    await importButton(wrapper).trigger("click");
    await flushPromises();

    await wrapper.setProps({ visible: false });
    await wrapper.setProps({ visible: true });

    expect(wrapper.find('[data-tab="ollama"]').classes()).toContain("is-active");
    expect((wrapper.find(".add-model-pull-input").element as HTMLInputElement).value).toBe("");
    expect(wrapper.find(".add-model-error").exists()).toBe(false);

    await openLocalTab(wrapper);
    expect(getLocalWeights).toHaveBeenCalledTimes(2);
    expect(fileRows(wrapper).some((row) => row.classes().includes("is-active"))).toBe(false);
    expect((wrapper.find(".add-model-import-input").element as HTMLInputElement).value).toBe("");
  });
});
