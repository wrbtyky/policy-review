import type {ReactNode} from "react";

type ConsentState = Record<string, boolean>;

type Props = {
  checks: ConsentState;
  onToggle: (key: string, checked: boolean) => void;
  onAccept: () => void;
  versionStamp: ReactNode;
};

export default function ConsentScreen({checks, onToggle, onAccept, versionStamp}: Props) {
  const ready = Boolean(checks.privacy && checks.reference && checks.unofficial);
  return (
    <main className="consent-screen">
      <section className="consent-card" aria-labelledby="consent-title">
        <p className="eyebrow">衡见 · 独立保单检视</p>
        <h1 id="consent-title">使用前请确认</h1>
        <p className="consent-intro">
          三项声明必须逐项阅读并勾选，确认后才能进入上传页面。本次确认只在当前浏览器会话内有效。
        </p>

        <div className="consent-list">
          <label className="consent-item">
            <input
              type="checkbox"
              checked={Boolean(checks.privacy)}
              onChange={(event) => onToggle("privacy", event.target.checked)}
            />
            <div>
              <strong>1. 数据保留与保密责任</strong>
              <ul className="consent-bullets">
                <li>原 PDF 仅在服务器临时内存盘处理，完成、失败或超时后清理；PDF 密码不落库。</li>
                <li>本机原文对照仅在浏览器内读取，关闭页面后需重新选择文件。</li>
                <li>
                  在线检视记录默认按 7 天期限清理；
                  <strong>当前备份自动清理停用，加密备份可能保留超过七天，暂不保证七天内删除</strong>
                  ，删除在线资料不会立即擦除历史备份。
                </li>
                <li>你主动下载或转发的副本不受服务器控制；写入 Hermes/Nowledge 的外部归档需主动删除才会申请撤回。</li>
                <li>各账号独立隔离，未绑定账号无法使用其他账号的 Hermes；服务器运维者在授权运维中具有潜在技术访问能力，不能保证绝对无法读取。</li>
                <li>平台不得将资料用于联系客户、营销或模型训练；操作人须获得客户授权并妥善保管副本。</li>
              </ul>
            </div>
          </label>

          <label className="consent-item">
            <input
              type="checkbox"
              checked={Boolean(checks.reference)}
              onChange={(event) => onToggle("reference", event.target.checked)}
            />
            <div>
              <strong>2. 结论来源与使用限制</strong>
              <p>
                所有结论均基于操作人上传的 PDF 文档及当前规则生成。系统仍可能存在识别错误、资料缺失或需优化之处，
                所有内容仅供参考与核对，正式决定前必须对照保险合同并人工复核。
              </p>
            </div>
          </label>

          <label className="consent-item">
            <input
              type="checkbox"
              checked={Boolean(checks.unofficial)}
              onChange={(event) => onToggle("unofficial", event.target.checked)}
            />
            <div>
              <strong>3. 非官方系统声明</strong>
              <p>
                本系统并非任何保险公司的官方系统，不代表保险公司意见或承诺，仅用于保单资料整理与核对。
                保险责任、金额、状态及最终解释均以保险合同和保险公司核定为准。
              </p>
            </div>
          </label>
        </div>

        <button type="button" className="consent-submit" disabled={!ready} onClick={onAccept}>
          我已阅读并同意以上三项声明
        </button>
        <div className="consent-footer">{versionStamp}</div>
      </section>
    </main>
  );
}
