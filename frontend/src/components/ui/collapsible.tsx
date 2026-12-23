import { useRef, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";

interface CollapsibleProps {
  title: string;
  children: React.ReactNode;
  defaultOpen?: boolean;
}

export function Collapsible({ title, children, defaultOpen = false }: CollapsibleProps) {
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);

  return (
    <div
      className="border border-app-border rounded-lg bg-white overflow-hidden"
      onMouseDown={(e) => {
        dragStartRef.current = { x: e.clientX, y: e.clientY };
      }}
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("a, button, input, select, textarea, label, audio, video, [contenteditable]")) return;
        // A drag that ends in a click (e.g. selecting text) must not
        // toggle: only a real click without movement closes/opens.
        const start = dragStartRef.current;
        if (start && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5) return;
        if (window.getSelection && window.getSelection()?.toString()) return;
        setIsOpen(!isOpen);
      }}
    >
      <button
        type="button"
        onClick={() => {
          if (window.getSelection && window.getSelection()?.toString()) return;
          setIsOpen(!isOpen);
        }}
        className="flex items-center justify-between w-full p-3 text-xs font-medium text-app-text hover:bg-app-bg-tertiary/20 transition-colors"
      >
        {title}
        {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      {isOpen && <div className="p-3 pt-0">{children}</div>}
    </div>
  );
}

export default Collapsible;