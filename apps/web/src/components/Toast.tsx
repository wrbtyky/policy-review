export type ToastTone = "info" | "success" | "error";

type Props = {
  message: string;
  tone?: ToastTone;
  onDismiss: () => void;
};

export function inferToastTone(message: string): ToastTone {
  if (!message) return "info";
  if (/失败|错误|不能|无效|不足|冲突|过期|超时|拒绝|缺失|未开通|必填|至少/.test(message)) {
    return "error";
  }
  if (/已保存|已完成|已确认|已创建|已导出|已生成|已绑定|已更新|已标记|已同步|已重置|已删除/.test(message)) {
    return "success";
  }
  return "info";
}

export default function Toast({message, tone, onDismiss}: Props) {
  if (!message) return null;
  const resolvedTone = tone || inferToastTone(message);
  return (
    <div
      className={`app-toast tone-${resolvedTone}`}
      role={resolvedTone === "error" ? "alert" : "status"}
      aria-live={resolvedTone === "error" ? "assertive" : "polite"}
    >
      <span className="app-toast-dot" aria-hidden="true" />
      <p>{message}</p>
      <button type="button" className="app-toast-close" onClick={onDismiss} aria-label="关闭提示">
        ×
      </button>
    </div>
  );
}
