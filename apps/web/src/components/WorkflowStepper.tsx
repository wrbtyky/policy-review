type Props = {
  status: string;
  unresolvedCount: number;
  synced?: boolean;
};

export default function WorkflowStepper({status, unresolvedCount, synced}: Props) {
  const isConfirmed = status === "confirmed";
  const steps = [
    {
      num: "01",
      title: "逐单校验",
      detail: isConfirmed ? "已核对" : unresolvedCount > 0 ? `待处理 ${unresolvedCount} 项` : "可以确认",
      state: isConfirmed ? "done" : "current",
    },
    {
      num: "02",
      title: "确认快照",
      detail: isConfirmed ? "已锁定正式版" : "确认后可导出",
      state: isConfirmed ? "done" : unresolvedCount === 0 ? "ready" : "pending",
    },
    {
      num: "03",
      title: "导出报告",
      detail: isConfirmed ? "PDF / 速览图 / HTML" : "等待确认",
      state: isConfirmed ? "current" : "pending",
    },
    {
      num: "04",
      title: "归档追踪",
      detail: synced ? "已归档" : "可选同步与提醒",
      state: synced ? "done" : isConfirmed ? "ready" : "pending",
    },
  ];
  return (
    <ol className="workflow-stepper" aria-label="检视流程步骤">
      {steps.map((step) => (
        <li key={step.num} className={`step-${step.state}`}>
          <span className="step-num">{step.state === "done" ? "✓" : step.num}</span>
          <div>
            <b>{step.title}</b>
            <small>{step.detail}</small>
          </div>
        </li>
      ))}
    </ol>
  );
}
