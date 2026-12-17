import { X } from "lucide-react";
import { closePanel } from "../store";

/** Frame of a side panel: title with a close button, scrolling body, optional footer. */
export function PanelShell({ title, children, footer }: { title: string; children: React.ReactNode; footer?: React.ReactNode }) {
  return (
    <>
      <div className="panel-head">
        <h3>{title}</h3>
        <button className="icon-btn" onClick={closePanel}>
          <X size={18} />
        </button>
      </div>
      <div className="panel-body">{children}</div>
      {footer && <div className="panel-foot">{footer}</div>}
    </>
  );
}
