export type ExportFormat = "pdf" | "png" | "summary_png" | "html";

type Props = {
  exportPassword: string;
  onPasswordChange: (value: string) => void;
  exporting: ExportFormat | null;
  exportElapsed: number;
  onDownload: (format: ExportFormat) => void;
};

const FORMAT_LABELS: Record<ExportFormat, string> = {
  pdf: "PDF",
  summary_png: "微信摘要长图",
  png: "完整长图",
  html: "加密离线 HTML",
};

export default function ExportPanel({
  exportPassword,
  onPasswordChange,
  exporting,
  exportElapsed,
  onDownload,
}: Props) {
  return (
    <div className="exports" id="export-panel">
      <div className="exports-head">
        <h3>导出正式报告</h3>
        <p>
          PDF 密码可选（建议设置 8 位以上密码）；离线 HTML 必须设置至少 8 位密码；微信摘要长图与完整长图均无法加密，转发前请注意隐私。
        </p>
        {exporting && (
          <strong className="export-progress" role="status">
            正在生成 {FORMAT_LABELS[exporting]} · 已等待 {exportElapsed} 秒，请不要重复点击
          </strong>
        )}
      </div>
      <label className="export-password-field">
        <span>导出打开密码（HTML 必填至少 8 位，PDF 可选）</span>
        <input
          type="password"
          value={exportPassword}
          onChange={(event) => onPasswordChange(event.target.value)}
          placeholder="PDF 可选密码 · 离线 HTML 必填至少 8 位"
          autoComplete="new-password"
        />
      </label>
      <div className="export-actions">
        <button type="button" disabled={exporting !== null} onClick={() => onDownload("pdf")}>
          {exporting === "pdf" ? `生成中 ${exportElapsed}s` : exportPassword ? "加密 PDF" : "PDF（未加密）"}
        </button>
        <button
          type="button"
          className="summary-export"
          disabled={exporting !== null}
          onClick={() => onDownload("summary_png")}
        >
          {exporting === "summary_png" ? `生成中 ${exportElapsed}s` : "微信摘要长图（3屏速览）"}
        </button>
        <button
          type="button"
          className="unencrypted-export"
          disabled={exporting !== null}
          onClick={() => onDownload("png")}
        >
          {exporting === "png" ? `生成中 ${exportElapsed}s` : "长图（未加密）"}
        </button>
        <button type="button" disabled={exporting !== null} onClick={() => onDownload("html")}>
          {exporting === "html" ? `生成中 ${exportElapsed}s` : "加密离线 HTML"}
        </button>
      </div>
    </div>
  );
}
