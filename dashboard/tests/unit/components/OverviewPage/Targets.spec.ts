import { beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { createTestingPinia } from "@pinia/testing";
import Targets from "@/components/OverviewPage/Targets.vue";
import { useMomosStore } from "@/store/momos_store";
import type { ResponseTarget } from "@/api";

vi.mock("vue-i18n", () => ({
  useI18n: () => ({ t: (key: string) => key }),
}));

vi.mock("vue3-toastify", () => ({
  toast: {
    error: vi.fn(),
    success: vi.fn(),
    POSITION: { TOP_CENTER: "top-center" },
  },
}));

vi.mock("@/utils/download", () => ({
  downloadFile: vi.fn(),
}));

import { toast } from "vue3-toastify";
import { downloadFile } from "@/utils/download";

function makeTarget(overrides: Partial<ResponseTarget> = {}): ResponseTarget {
  return {
    id: "target-1",
    project_id: "project-a",
    name: "Target 1",
    ipv4: null,
    ipv6: null,
    description: null,
    ports: null,
    task_duration: null,
    run_mode: "timer",
    safety_cap_duration: null,
    ...overrides,
  };
}

function mountComponent(
  targets: ResponseTarget[],
  opts: { runningTargetId?: string | null } = {},
) {
  const pinia = createTestingPinia({
    stubActions: true,
    initialState: {
      momos: {
        openedProject: "project-a",
        targets,
        running_targets: { "project-a": opts.runningTargetId ?? null },
      },
    },
  });
  const store = useMomosStore(pinia);

  // AgentRunButton's own onMounted lifecycle (API polling, websocket hooks)
  // is irrelevant to the generate-report button under test here, so it's
  // stubbed out the same way AISettings.spec.ts/SettingsDialog.spec.ts stub
  // unrelated child components.
  const wrapper = mount(Targets, {
    global: { plugins: [pinia], stubs: { AgentRunButton: true } },
  });

  return { wrapper, store };
}

describe("Targets generate-report button", () => {
  beforeEach(() => {
    vi.mocked(downloadFile).mockReset().mockResolvedValue(undefined);
    vi.mocked(toast.error).mockClear();
  });

  it("is disabled and does not call downloadFile when the target is busy", async () => {
    const target = makeTarget();
    const { wrapper } = mountComponent([target], { runningTargetId: target.id });

    const reportButton = wrapper.find(".generate-report-button");
    expect(reportButton.classes()).toContain("disabled");

    await reportButton.trigger("click");

    expect(downloadFile).not.toHaveBeenCalled();
  });

  it("calls downloadFile with the target's report URL and a filename containing the target's name when not busy", async () => {
    const target = makeTarget({ id: "target-1", name: "My Target" });
    const { wrapper } = mountComponent([target], { runningTargetId: null });

    const reportButton = wrapper.find(".generate-report-button");
    expect(reportButton.classes()).not.toContain("disabled");

    await reportButton.trigger("click");

    expect(downloadFile).toHaveBeenCalledTimes(1);
    const [url, filename] = vi.mocked(downloadFile).mock.calls[0]!;
    expect(url).toContain(`/api/target/${target.id}/report`);
    expect(filename).toContain(target.name);
  });

  it("shows a toast error when downloadFile rejects", async () => {
    const target = makeTarget();
    vi.mocked(downloadFile).mockReset().mockRejectedValue(new Error("boom"));
    const { wrapper } = mountComponent([target], { runningTargetId: null });

    const reportButton = wrapper.find(".generate-report-button");
    await reportButton.trigger("click");
    await vi.waitFor(() => {
      expect(toast.error).toHaveBeenCalledTimes(1);
    });
  });
});
