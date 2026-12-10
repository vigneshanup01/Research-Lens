import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { validateUpload } from "../lib/validation";
import { UploadDropzone } from "./UploadDropzone";

const pdf = (name = "paper.pdf", size = 10) =>
  new File([new Uint8Array(size)], name, { type: "application/pdf" });

function choose(files: File[]) {
  fireEvent.change(screen.getByTestId("file-input"), { target: { files } });
}

describe("validateUpload", () => {
  it("accepts PDFs by type or extension", () => {
    expect(validateUpload(pdf())).toBeNull();
    expect(validateUpload(new File(["x"], "scan.PDF", { type: "" }))).toBeNull();
  });

  it("rejects other types, empty files and oversize files", () => {
    expect(validateUpload(new File(["x"], "notes.txt", { type: "text/plain" }))).toBe("Not a PDF");
    expect(validateUpload(pdf("empty.pdf", 0))).toBe("File is empty");
    expect(validateUpload(pdf("big.pdf", 2048), 1024)).toBe("Larger than 1 KB");
  });
});

describe("UploadDropzone", () => {
  it("passes valid files on and lists the rejected ones", () => {
    const onFiles = vi.fn();
    render(<UploadDropzone onFiles={onFiles} maxBytes={1024} />);

    const good = pdf("good.pdf");
    choose([good, new File(["x"], "image.png", { type: "image/png" }), pdf("huge.pdf", 4096)]);

    expect(onFiles).toHaveBeenCalledWith([good]);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("image.png: Not a PDF");
    expect(alert).toHaveTextContent("huge.pdf: Larger than 1 KB");
  });

  it("accepts dropped files", () => {
    const onFiles = vi.fn();
    render(<UploadDropzone onFiles={onFiles} />);
    const file = pdf();
    fireEvent.drop(screen.getByText(/Drop PDFs here/).closest("label")!, {
      dataTransfer: { files: [file] },
    });
    expect(onFiles).toHaveBeenCalledWith([file]);
  });

  it("does nothing when disabled", () => {
    const onFiles = vi.fn();
    render(<UploadDropzone onFiles={onFiles} disabled />);
    expect(screen.getByText(/not allowed for viewers/)).toBeInTheDocument();
    choose([pdf()]);
    expect(onFiles).not.toHaveBeenCalled();
  });
});
