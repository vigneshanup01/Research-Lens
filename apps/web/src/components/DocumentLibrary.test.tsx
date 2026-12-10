import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { makeDocument } from "../test/fetchMock";
import { DocumentLibrary } from "./DocumentLibrary";
import { StatusBadge } from "./StatusBadge";

const noop = () => {};

describe("StatusBadge", () => {
  it.each([
    ["uploaded", "Queued"],
    ["parsing", "Parsing"],
    ["embedding", "Embedding"],
    ["indexed", "Indexed"],
    ["failed", "Failed"],
  ] as const)("labels %s as %s", (status, label) => {
    render(<StatusBadge status={status} />);
    expect(screen.getByText(label)).toHaveAttribute("data-status", status);
  });
});

describe("DocumentLibrary", () => {
  it("shows an empty state", () => {
    render(
      <DocumentLibrary
        documents={[]}
        uploads={[]}
        canEdit
        onRetry={noop}
        onDelete={noop}
        onDismissUpload={noop}
      />,
    );
    expect(screen.getByText(/No documents yet/)).toBeInTheDocument();
  });

  it("renders each document with its status and stage progress", () => {
    const failed = makeDocument({
      id: "d2",
      filename: "broken.pdf",
      title: null,
      status: "failed",
      error: "embed failed after 3 attempts: embedder offline",
    });
    render(
      <DocumentLibrary
        documents={[makeDocument(), failed]}
        uploads={[]}
        canEdit
        onRetry={noop}
        onDelete={noop}
        onDismissUpload={noop}
      />,
    );
    const [indexedRow, failedRow] = screen.getAllByTestId("document-row");
    expect(within(indexedRow).getByText("A Paper")).toBeInTheDocument();
    expect(within(indexedRow).getByText("Indexed")).toBeInTheDocument();
    expect(within(indexedRow).getByText(/12 pages · 2 KB/)).toBeInTheDocument();
    expect(within(indexedRow).getByText("Parse: succeeded")).toBeInTheDocument();
    expect(within(indexedRow).queryByText("Retry")).not.toBeInTheDocument();

    expect(within(failedRow).getByText("broken.pdf")).toBeInTheDocument();
    expect(within(failedRow).getByText("Failed")).toBeInTheDocument();
    expect(within(failedRow).getByText(/embedder offline/)).toBeInTheDocument();
  });

  it("offers retry for failed documents and delete for all, to editors only", () => {
    const onRetry = vi.fn();
    const onDelete = vi.fn();
    const failed = makeDocument({ status: "failed" });
    const { rerender } = render(
      <DocumentLibrary
        documents={[failed]}
        uploads={[]}
        canEdit
        onRetry={onRetry}
        onDelete={onDelete}
        onDismissUpload={noop}
      />,
    );
    fireEvent.click(screen.getByText("Retry"));
    expect(onRetry).toHaveBeenCalledWith(failed);
    fireEvent.click(screen.getByLabelText("Delete paper.pdf"));
    expect(onDelete).toHaveBeenCalledWith(failed);

    rerender(
      <DocumentLibrary
        documents={[failed]}
        uploads={[]}
        canEdit={false}
        onRetry={onRetry}
        onDelete={onDelete}
        onDismissUpload={noop}
      />,
    );
    expect(screen.queryByText("Retry")).not.toBeInTheDocument();
    expect(screen.queryByText("Delete")).not.toBeInTheDocument();
  });

  it("shows in-flight uploads and their errors", () => {
    const onDismiss = vi.fn();
    render(
      <DocumentLibrary
        documents={[]}
        uploads={[
          { key: "a", name: "sending.pdf", progress: 0.4 },
          { key: "b", name: "rejected.pdf", progress: null, error: "Only PDF files are accepted." },
        ]}
        canEdit
        onRetry={noop}
        onDelete={noop}
        onDismissUpload={onDismiss}
      />,
    );
    const [sending, rejected] = screen.getAllByTestId("upload-row");
    expect(within(sending).getByText("Uploading…")).toBeInTheDocument();
    expect(within(rejected).getByRole("alert")).toHaveTextContent("Only PDF files are accepted.");
    fireEvent.click(within(rejected).getByText("Dismiss"));
    expect(onDismiss).toHaveBeenCalledWith("b");
  });
});
