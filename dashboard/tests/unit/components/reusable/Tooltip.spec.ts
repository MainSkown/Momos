import { describe, it, expect, vi, afterEach, beforeEach } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import Tooltip from "@/components/reusable/Tooltip.vue";

const OFFSET = 10;
const BOX_HEIGHT = 200;
const TRIGGER_HEIGHT = 30;

const VIEWPORT_MARGIN = 24;
const VIEWPORT_HEIGHT = 600;

function mockLayout(triggerTop: number, boxHeight = BOX_HEIGHT) {
  return vi
    .spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockImplementation(function (this: HTMLElement) {
      if (this.classList.contains("tooltip-text")) {
        return { top: 0, bottom: boxHeight, left: 0, right: 100, width: 100, height: boxHeight } as DOMRect;
      }
      return {
        top: triggerTop,
        bottom: triggerTop + TRIGGER_HEIGHT,
        left: 500,
        right: 600,
        width: 100,
        height: TRIGGER_HEIGHT,
      } as DOMRect;
    });
}

function mountTooltip(
  props: Record<string, unknown> = {},
  slots: Record<string, string> = { default: "<button>trigger</button>" },
) {
  return mount(Tooltip, {
    props: { message: "hello tip", ...props },
    slots,
    global: { stubs: { teleport: true } },
  });
}

async function hover(wrapper: ReturnType<typeof mountTooltip>) {
  await wrapper.find(".tooltip").trigger("mouseenter");
  await flushPromises();
}

describe("Tooltip", () => {
  const originalInnerHeight = window.innerHeight;

  beforeEach(() => {
    window.innerHeight = VIEWPORT_HEIGHT;
  });

  afterEach(() => {
    window.innerHeight = originalInnerHeight;
    vi.restoreAllMocks();
  });

  it("renders nothing until hovered", () => {
    const wrapper = mountTooltip();
    expect(wrapper.find(".tooltip-text").exists()).toBe(false);
  });

  it("shows the message on mouseenter and hides it on mouseleave", async () => {
    const wrapper = mountTooltip();
    await hover(wrapper);
    expect(wrapper.find(".tooltip-text").text()).toBe("hello tip");

    await wrapper.find(".tooltip").trigger("mouseleave");
    expect(wrapper.find(".tooltip-text").exists()).toBe(false);
  });

  it("renders the content slot instead of the message", async () => {
    const wrapper = mountTooltip({}, { default: "<button>trigger</button>", content: "<b class='rich'>name</b>" });
    await hover(wrapper);
    expect(wrapper.find(".tooltip-text .rich").exists()).toBe(true);
    expect(wrapper.find(".tooltip-text").text()).not.toContain("hello tip");
  });

  it("renders the content slot when no message is given", async () => {
    const wrapper = mountTooltip({ message: undefined }, { default: "<button>trigger</button>", content: "<b class='rich'>name</b>" });
    await hover(wrapper);
    expect(wrapper.find(".tooltip-text .rich").exists()).toBe(true);
  });

  it("left-aligns the box only when align is start", async () => {
    const centered = mountTooltip();
    await hover(centered);
    expect(centered.find(".tooltip-text").classes()).not.toContain("tooltip-text--start");

    const start = mountTooltip({ align: "start" });
    await hover(start);
    expect(start.find(".tooltip-text").classes()).toContain("tooltip-text--start");
  });

  it("makes the trigger wrapper block-level only when block is set", () => {
    const inline = mountTooltip();
    expect(inline.find(".tooltip").classes()).not.toContain("tooltip--block");
    expect(inline.find(".tooltip-trigger").classes()).not.toContain("tooltip-trigger--block");

    const block = mountTooltip({ block: true });
    expect(block.find(".tooltip").classes()).toContain("tooltip--block");
    expect(block.find(".tooltip-trigger").classes()).toContain("tooltip-trigger--block");
  });

  it("places the box above the trigger when there is room", async () => {
    mockLayout(400);
    const wrapper = mountTooltip();
    await hover(wrapper);

    const box = wrapper.find(".tooltip-text");
    expect(box.classes()).not.toContain("tooltip-text--below");
    expect((box.element as HTMLElement).style.top).toBe(`${400 - OFFSET}px`);
  });

  it("flips the box below the trigger when the measured box does not fit above", async () => {
    mockLayout(20);
    const wrapper = mountTooltip();
    await hover(wrapper);

    const box = wrapper.find(".tooltip-text");
    expect(box.classes()).toContain("tooltip-text--below");
    expect((box.element as HTMLElement).style.top).toBe(`${20 + TRIGGER_HEIGHT + OFFSET}px`);
  });

  it("falls back to below when the box fits below but not above", async () => {
    mockLayout(100, 300);
    const wrapper = mountTooltip();
    await hover(wrapper);

    const classes = wrapper.find(".tooltip-text").classes();
    expect(classes).toContain("tooltip-text--below");
    expect(classes).not.toContain("tooltip-text--overlay");
  });

  it("reserves the CSS placement shift so an above box never crosses the viewport margin", async () => {
    // Room above is 100 - 10 (offset) - 24 (margin) = 66, but the CSS shifts the box another 10px up.
    mockLayout(100, 60);
    const wrapper = mountTooltip();
    await hover(wrapper);

    expect(wrapper.find(".tooltip-text").classes()).toContain("tooltip-text--below");
  });

  describe("when the box fits neither above nor below", () => {
    const TALL_BOX = 540;

    async function hoverTall(triggerTop: number) {
      mockLayout(triggerTop, TALL_BOX);
      const wrapper = mountTooltip();
      await hover(wrapper);
      const box = wrapper.find(".tooltip-text");
      return { box, top: parseFloat((box.element as HTMLElement).style.top) };
    }

    it("overlays the box inside the viewport instead of cutting it off", async () => {
      const { box, top } = await hoverTall(100);

      expect(box.classes()).toContain("tooltip-text--overlay");
      expect(box.classes()).not.toContain("tooltip-text--below");
      expect(top).toBeGreaterThanOrEqual(VIEWPORT_MARGIN);
      expect(top).toBeLessThanOrEqual(VIEWPORT_HEIGHT - TALL_BOX - VIEWPORT_MARGIN);
    });

    it("pulls an overlay near the bottom edge back up so its bottom stays visible", async () => {
      const { top } = await hoverTall(500);
      expect(top).toBe(VIEWPORT_HEIGHT - TALL_BOX - VIEWPORT_MARGIN);
    });

    it("pushes an overlay near the top edge down to the margin", async () => {
      const { top } = await hoverTall(0);
      expect(top).toBe(VIEWPORT_MARGIN);
    });
  });

  it("keeps the box hidden while it is measured and reveals it afterwards", async () => {
    const visibilityWhenMeasured: string[] = [];
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (this.classList.contains("tooltip-text")) visibilityWhenMeasured.push(this.style.visibility);
      return { top: 400, bottom: 430, left: 500, right: 600, width: 100, height: 30 } as DOMRect;
    });
    const wrapper = mountTooltip();
    await hover(wrapper);

    expect(visibilityWhenMeasured).toContain("hidden");
    expect((wrapper.find(".tooltip-text").element as HTMLElement).style.visibility).toBe("");
  });
});
