import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadFile } from "@/utils/download";

const PDF_BYTES = new Blob(["pdf bytes"], { type: "application/pdf" });

function stubFetch(response: Partial<Response>) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
}

beforeEach(() => {
  URL.createObjectURL = vi.fn().mockReturnValue("blob:report");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  Reflect.deleteProperty(URL, "createObjectURL");
  Reflect.deleteProperty(URL, "revokeObjectURL");
});

describe("downloadFile", () => {
  it("saves the response blob under the given filename via a clicked anchor", async () => {
    stubFetch({ ok: true, blob: async () => PDF_BYTES });
    const clicked: { href: string; download: string | null }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push({ href: this.href, download: this.getAttribute("download") });
    });

    await downloadFile("/api/report", "report.pdf");

    expect(URL.createObjectURL).toHaveBeenCalledWith(PDF_BYTES);
    expect(clicked).toEqual([{ href: "blob:report", download: "report.pdf" }]);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:report");
  });

  it("rejects with the status code and creates no object URL when the response is not ok", async () => {
    stubFetch({ ok: false, status: 500 });

    await expect(downloadFile("/api/report", "report.pdf")).rejects.toThrow("500");
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
});
