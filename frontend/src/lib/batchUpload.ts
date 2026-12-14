import {
  type AllowedMimeType,
  validateFileClientSide,
} from "./uploadClient";

export const MAX_BATCH_FILES = 20;

export interface BatchFileCandidate {
  id: string;
  file: File;
  contentType: AllowedMimeType | null;
  isImage: boolean;
  error: string | null;
}

export interface BatchSelection {
  items: BatchFileCandidate[];
  error: string | null;
}

export function validateBatchSelection(files: readonly File[]): BatchSelection {
  if (files.length > MAX_BATCH_FILES) {
    return {
      items: files.slice(0, MAX_BATCH_FILES).map(toCandidate),
      error: `Chỉ xử lý tối đa ${MAX_BATCH_FILES} tệp mỗi lần; các tệp còn lại chưa được thêm.`,
    };
  }

  return {
    items: files.map(toCandidate),
    error: null,
  };
}

export async function runWithConcurrency<T>(
  items: readonly T[],
  concurrency: number,
  worker: (item: T) => Promise<void>,
): Promise<void> {
  let nextIndex = 0;
  const safeConcurrency = Math.max(1, Math.min(concurrency, items.length || 1));
  const runners = Array.from({ length: safeConcurrency }, async () => {
    while (nextIndex < items.length) {
      const item = items[nextIndex];
      if (item === undefined) break;
      nextIndex += 1;
      await worker(item);
    }
  });
  await Promise.all(runners);
}

function toCandidate(file: File, index: number): BatchFileCandidate {
  const check = validateFileClientSide(file);
  return {
    id: `${file.name}-${file.size}-${file.lastModified}-${index}`,
    file,
    contentType: check.ok ? check.contentType : null,
    isImage: check.ok ? check.isImage : false,
    error: check.ok ? null : check.error,
  };
}
