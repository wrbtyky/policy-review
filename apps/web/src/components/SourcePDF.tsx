import {useEffect, useRef, useState} from "react";
import type {PDFDocumentProxy, PDFDocumentLoadingTask, RenderTask} from "pdfjs-dist";
import type {SourceDocument, SourceTarget} from "../types";

type Props = {documents: SourceDocument[]; files: Record<string, File>; target: SourceTarget; onClose: () => void};

export default function SourcePDF({documents, files, target, onClose}: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const task = useRef<PDFDocumentLoadingTask | null>(null);
  const render = useRef<RenderTask | null>(null);
  const passwordReply = useRef<((password: string) => void) | null>(null);
  const [document, setDocument] = useState<PDFDocumentProxy | null>(null);
  const [sourceId, setSourceId] = useState(target.source_file_id || (documents.length === 1 ? documents[0].source_file_id : ""));
  const [file, setFile] = useState<File | null>(files[sourceId] || null);
  const [page, setPage] = useState(target.page);
  const [zoom, setZoom] = useState(1);
  const [password, setPassword] = useState("");
  const [needsPassword, setNeedsPassword] = useState(false);
  const [message, setMessage] = useState("请在本机选择原 PDF。文件不会再次上传。");

  useEffect(() => {
    dialog.current?.showModal();
    return () => { render.current?.cancel(); void task.current?.destroy(); passwordReply.current = null; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setDocument(null); setNeedsPassword(false); setPassword(""); passwordReply.current = null;
    render.current?.cancel();
    const previous = task.current;
    task.current = null;
    void (async () => {
      await previous?.destroy();
      const source = documents.find((item) => item.source_file_id === sourceId);
      if (!source?.sha256) { setMessage("这份旧记录没有原文件指纹。请重新上传解析后再做可信原文对照。"); return; }
      if (!file) { setMessage("请选择对应的原始 PDF；只在本机读取，不上传。"); return; }
      try {
        setMessage("正在校验本机文件指纹…");
        const data = await file.arrayBuffer();
        const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)), (value) => value.toString(16).padStart(2, "0")).join("");
        if (cancelled) return;
        if (hash !== source.sha256) { setMessage("文件指纹不一致，请选择当时上传的原始文件，不能用其他报告替代。"); return; }
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).href;
        const base = `${import.meta.env.BASE_URL}pdf-assets/`;
        const loading = pdfjs.getDocument({data: new Uint8Array(data),
          enableXfa: false, cMapUrl: `${base}cmaps/`, cMapPacked: true,
          standardFontDataUrl: `${base}standard_fonts/`, wasmUrl: `${base}wasm/`});
        if (cancelled) { await loading.destroy(); return; }
        task.current = loading;
        loading.onPassword = (reply: (value: string) => void, reason: number) => {
          if (cancelled) return;
          passwordReply.current = reply; setNeedsPassword(true);
          setMessage(reason === 2 ? "密码未通过，请重试。密码不会发送到服务器。" : "请输入原 PDF 密码；仅在本机解锁。");
        };
        const opened = await loading.promise;
        if (cancelled) { await loading.destroy(); return; }
        setDocument(opened); setPage(Math.max(1, Math.min(target.page, opened.numPages)));
        setNeedsPassword(false); setPassword(""); passwordReply.current = null;
        setMessage("已验证原文件一致。请逐项对照；页码定位不代表字段已人工核实。");
      } catch {
        if (!cancelled) setMessage("本机预览未成功，请重选文件或检查密码；不会改动报告数据。");
      }
    })();
    return () => { cancelled = true; render.current?.cancel(); void task.current?.destroy(); };
  }, [file, sourceId, documents, target.page]);

  useEffect(() => {
    if (!document || !canvas.current) return;
    let cancelled = false;
    void (async () => {
      try {
        render.current?.cancel();
        const pdfPage = await document.getPage(page);
        if (cancelled || !canvas.current) return;
        const initial = pdfPage.getViewport({scale: 1});
        const available = Math.max(200, (viewport.current?.clientWidth || 600) - 16);
        const view = pdfPage.getViewport({scale: available / initial.width * zoom});
        const ratio = Math.min(window.devicePixelRatio || 1, 2);
        const surface = canvas.current;
        surface.width = Math.ceil(view.width * ratio); surface.height = Math.ceil(view.height * ratio);
        surface.style.width = `${view.width}px`; surface.style.height = `${view.height}px`;
        const running = pdfPage.render({canvas: surface, viewport: view, transform: [ratio, 0, 0, ratio, 0, 0]});
        render.current = running;
        await running.promise;
      } catch (error) {
        if (!cancelled && (error as Error).name !== "RenderingCancelledException") setMessage("此页未能显示，请重试或在本机 PDF 阅读器核对。");
      }
    })();
    return () => { cancelled = true; render.current?.cancel(); };
  }, [document, page, zoom]);

  return <dialog className="source-dialog" ref={dialog} onCancel={onClose} aria-labelledby="source-dialog-title">
    <header><div><h3 id="source-dialog-title">原文对照</h3><p>{target.label} · 来源 P{target.page}</p></div><button type="button" onClick={onClose}>关闭</button></header>
    <p className="source-privacy">本机查看，不上传、不缓存。关闭对照窗口即释放解锁文档；不要在共用设备上遗留文件。</p>
    {documents.length > 1 && <label>原始文件<select value={sourceId} onChange={(event) => {setSourceId(event.target.value); setFile(files[event.target.value] || null);}}><option value="">请选择来源文件</option>{documents.map((item, index) => <option key={item.source_file_id} value={item.source_file_id}>文件 {index + 1} · {item.page_count} 页 · 指纹 {item.sha256.slice(0, 8)}</option>)}</select></label>}
    <label>重新选择本机原 PDF<input type="file" accept="application/pdf" disabled={!sourceId} onChange={(event) => setFile(event.target.files?.[0] || null)} /></label>
    <p role="status">{message}</p>
    {needsPassword && <form onSubmit={(event) => {event.preventDefault(); passwordReply.current?.(password); setPassword(""); setNeedsPassword(false);}}><label>本机解锁密码<input type="password" autoComplete="off" value={password} onChange={(event) => setPassword(event.target.value)} /></label><button>仅在本机解锁</button></form>}
    {document && <nav aria-label="原文翻页"><button disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button><span>P{page} / {document.numPages}</span><button disabled={page >= document.numPages} onClick={() => setPage(page + 1)}>下一页</button><button disabled={zoom <= 1} onClick={() => setZoom(Math.max(1, zoom - 0.5))}>缩小</button><button disabled={zoom >= 3} onClick={() => setZoom(Math.min(3, zoom + 0.5))}>放大</button></nav>}
    <div className="source-canvas" ref={viewport}>{document && <canvas ref={canvas} aria-label={`原始 PDF 第 ${page} 页`} />}</div>
  </dialog>;
}
