import { describe, expect, it } from "vitest";
import {
  MAX_BATCH_FILES,
  runWithConcurrency,
  validateBatchSelection,
} from "../lib/batchUpload";

function makeImage(name: string, size = 1024): File {
  return new File([new Uint8Array(size)], name, {
    type: "image/jpeg",
    lastModified: 1,
  });
}

describe("batch image upload helpers", () => {
  it("accepts 10 valid images", () => {
    const result = validateBatchSelection(
      Array.from({ length: 10 }, (_, index) => makeImage(`image-${index}.jpg`)),
    );
    expect(result.items).toHaveLength(10);
    expect(result.items.every((item) => item.error === null)).toBe(true);
  });

  it("limits a selection to 20 files", () => {
    const result = validateBatchSelection(
      Array.from({ length: 21 }, (_, index) => makeImage(`image-${index}.jpg`)),
    );
    expect(result.items).toHaveLength(MAX_BATCH_FILES);
    expect(result.error).toContain("tối đa");
  });

  it("marks invalid file types without uploading them", () => {
    const invalid = new File(["bad"], "malware.exe", { type: "application/x-msdownload" });
    const result = validateBatchSelection([invalid]);
    expect(result.items[0]?.error).toBeTruthy();
    expect(result.items[0]?.contentType).toBeNull();
  });

  it("runs batch workers with bounded concurrency", async () => {
    let active = 0;
    let maxActive = 0;
    await runWithConcurrency([1, 2, 3, 4, 5], 3, async () => {
      active += 1;
      maxActive = Math.max(maxActive, active);
      await Promise.resolve();
      active -= 1;
    });
    expect(maxActive).toBeLessThanOrEqual(3);
  });
});
