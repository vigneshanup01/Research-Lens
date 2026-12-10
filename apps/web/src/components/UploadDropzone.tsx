import { useId, useRef, useState, type DragEvent } from "react";
import { MAX_UPLOAD_BYTES } from "../lib/api";
import { formatBytes } from "../lib/format";
import { validateUpload, type RejectedFile } from "../lib/validation";

interface Props {
  onFiles: (files: File[]) => void;
  disabled?: boolean;
  maxBytes?: number;
}

export function UploadDropzone({ onFiles, disabled = false, maxBytes = MAX_UPLOAD_BYTES }: Props) {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [rejected, setRejected] = useState<RejectedFile[]>([]);

  function accept(list: FileList | null) {
    if (!list || disabled) return;
    const good: File[] = [];
    const bad: RejectedFile[] = [];
    for (const file of Array.from(list)) {
      const reason = validateUpload(file, maxBytes);
      if (reason) bad.push({ name: file.name, reason });
      else good.push(file);
    }
    setRejected(bad);
    if (good.length) onFiles(good);
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    accept(event.dataTransfer.files);
  }

  return (
    <div>
      <label
        htmlFor={inputId}
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        data-dragging={dragging || undefined}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors ${
          disabled
            ? "cursor-not-allowed border-slate-200 bg-slate-50 text-slate-400"
            : dragging
              ? "border-sky-400 bg-sky-50 text-sky-700"
              : "border-slate-300 bg-white text-slate-600 hover:border-slate-400"
        }`}
      >
        <span className="text-sm font-medium">
          {disabled ? "Uploading is not allowed for viewers" : "Drop PDFs here, or click to choose"}
        </span>
        <span className="mt-1 text-xs text-slate-500">
          PDF only · up to {formatBytes(maxBytes)} each
        </span>
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          accept="application/pdf,.pdf"
          multiple
          disabled={disabled}
          className="sr-only"
          data-testid="file-input"
          onChange={(event) => {
            accept(event.target.files);
            // Allow choosing the same file again after a rejection.
            if (inputRef.current) inputRef.current.value = "";
          }}
        />
      </label>
      {rejected.length > 0 && (
        <ul role="alert" className="mt-2 space-y-1 text-sm text-rose-600">
          {rejected.map((file) => (
            <li key={file.name}>
              {file.name}: {file.reason}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
