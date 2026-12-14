import {fireEvent, render, screen, waitFor} from "@testing-library/react";
import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import SourcePDF from "./SourcePDF";

const pdf = vi.hoisted(() => ({getDocument: vi.fn(), destroy: vi.fn(), loading: {} as Record<string, unknown>}));
vi.mock("pdfjs-dist", () => ({GlobalWorkerOptions: {}, getDocument: pdf.getDocument}));
const hash = "01".repeat(32);
const documents = [{source_file_id: "file-1", sha256: hash, page_count: 3}];
const file = new File(["synthetic-only"], "synthetic.pdf", {type: "application/pdf"});
Object.defineProperty(file, "arrayBuffer", {value: async () => new Uint8Array([1, 2, 3]).buffer});

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {configurable: true,
    value: function (this: HTMLDialogElement) { this.setAttribute("open", ""); }});
  vi.stubGlobal("crypto", {subtle: {digest: vi.fn().mockResolvedValue(new Uint8Array(32).fill(1).buffer)}});
  pdf.loading = {destroy: pdf.destroy, promise: new Promise(() => {})};
  pdf.getDocument.mockReturnValue(pdf.loading);
});
afterEach(() => vi.unstubAllGlobals());

describe("SourcePDF", () => {
  it("checks the file hash before invoking the local PDF decoder", async () => {
    vi.stubGlobal("crypto", {subtle: {digest: vi.fn().mockResolvedValue(new Uint8Array(32).fill(2).buffer)}});
    render(<SourcePDF documents={documents} files={{"file-1": file}} target={{page: 2, label: "月度表"}} onClose={vi.fn()} />);
    expect(await screen.findByText(/文件指纹不一致/)).toBeInTheDocument();
    expect(pdf.getDocument).not.toHaveBeenCalled();
  });

  it("unlocks only in the decoder and destroys the task on close", async () => {
    const send = vi.fn();
    vi.stubGlobal("fetch", send);
    const {unmount} = render(<SourcePDF documents={documents} files={{"file-1": file}} target={{page: 2, label: "月度表"}} onClose={vi.fn()} />);
    await waitFor(() => expect(pdf.getDocument).toHaveBeenCalledOnce());
    const reply = vi.fn();
    const {act} = await import("@testing-library/react");
    act(() => (pdf.loading.onPassword as (reply: unknown, reason: number) => void)(reply, 1));
    fireEvent.change(screen.getByLabelText("本机解锁密码"), {target: {value: "synthetic-only-password"}});
    fireEvent.click(screen.getByRole("button", {name: "仅在本机解锁"}));
    expect(reply).toHaveBeenCalledWith("synthetic-only-password");
    expect(send).not.toHaveBeenCalled();
    unmount();
    expect(pdf.destroy).toHaveBeenCalled();
  });

  it("does not silently choose between multiple source files", () => {
    render(<SourcePDF documents={[...documents, {...documents[0], source_file_id: "file-2"}]} files={{}} target={{page: 2, label: "原文"}} onClose={vi.fn()} />);
    expect(screen.getByRole("combobox")).toHaveValue("");
    expect(pdf.getDocument).not.toHaveBeenCalled();
  });
});
