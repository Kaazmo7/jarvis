"use client";

import { isValidElement, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

type CopyButtonProps = {
  text: string;
  label?: string;
  className?: string;
};

export function CopyButton({ text, label = "Copy", className = "" }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  }

  return (
    <button
      type="button"
      onClick={copy}
      aria-label={copied ? "Copied" : label}
      className={className}
    >
      {copied ? "Copied" : label}
    </button>
  );
}

function CodeBlock({ children }: { children: ReactNode }) {
  const element = isValidElement<{ className?: string; children?: ReactNode }>(children)
    ? children
    : null;
  const code = String(element?.props.children ?? "").replace(/\n$/, "");
  const language = element?.props.className?.match(/language-([^\s]+)/)?.[1] ?? "code";

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-line bg-zinc-950">
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <span className="font-hudmono text-[10px] uppercase tracking-wider text-zinc-500">
          {language}
        </span>
        <CopyButton
          text={code}
          label="Copy code"
          className="rounded-md px-2 py-1 text-[10px] text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200"
        />
      </div>
      <pre className="overflow-x-auto p-3 font-hudmono text-xs leading-relaxed text-zinc-200">
        <code>{code}</code>
      </pre>
    </div>
  );
}

export default function MessageContent({ text }: { text: string }) {
  return (
    <div className="message-markdown">
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          a: ({ children, ...props }) => (
            <a {...props} target="_blank" rel="noreferrer" className="text-cyan-300 underline decoration-cyan-800 underline-offset-2 hover:text-cyan-200">
              {children}
            </a>
          ),
          code: ({ children, className, ...props }) => (
            <code {...props} className={`${className ?? ""} rounded bg-zinc-900 px-1.5 py-0.5 font-hudmono text-[0.85em] text-zinc-200`}>
              {children}
            </code>
          ),
          pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
          table: ({ children }) => (
            <div className="my-3 overflow-x-auto rounded-lg border border-line">
              <table className="w-full border-collapse text-left text-xs">{children}</table>
            </div>
          ),
          th: ({ children }) => <th className="border-b border-line bg-zinc-900 px-3 py-2 font-medium text-zinc-200">{children}</th>,
          td: ({ children }) => <td className="border-b border-line px-3 py-2 align-top text-zinc-300">{children}</td>,
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
