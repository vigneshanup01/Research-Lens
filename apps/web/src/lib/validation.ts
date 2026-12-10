import { MAX_UPLOAD_BYTES } from "./api";
import { formatBytes } from "./format";

export interface RejectedFile {
  name: string;
  reason: string;
}

/** Client-side checks for fast feedback; the server re-checks everything. */
export function validateUpload(file: File, maxBytes = MAX_UPLOAD_BYTES): string | null {
  const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) return "Not a PDF";
  if (file.size === 0) return "File is empty";
  if (file.size > maxBytes) return `Larger than ${formatBytes(maxBytes)}`;
  return null;
}
