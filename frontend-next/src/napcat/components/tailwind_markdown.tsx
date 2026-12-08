// Adapted from NapCat WebUI components/tailwind_markdown.tsx (MIT, bietiaop).
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

export default function TailwindMarkdown({ content }: { content: string }) {
  return <div className="space-y-2 leading-relaxed">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={['img']} components={{
      h1: ({node: _node, ...props}) => <h3 className="border-b border-[var(--line-soft)] pb-1 text-base font-bold" {...props} />,
      h2: ({node: _node, ...props}) => <h4 className="text-base font-semibold" {...props} />,
      h3: ({node: _node, ...props}) => <h5 className="font-semibold" {...props} />,
      a: ({node: _node, ...props}) => <a className="qa-link underline" target="_blank" rel="noopener noreferrer" {...props} />,
      ul: ({node: _node, ...props}) => <ul className="list-disc ps-5" {...props} />,
      ol: ({node: _node, ...props}) => <ol className="list-decimal ps-5" {...props} />,
      blockquote: ({node: _node, ...props}) => <blockquote className="border-s-2 border-[var(--line-soft)] ps-3 qa-muted" {...props} />,
      pre: ({node: _node, ...props}) => <pre className="nw-scrollbar overflow-x-auto rounded-lg bg-[var(--mauve-3)] p-2 font-mono text-xs" {...props} />,
      code: ({node: _node, ...props}) => <code className="font-mono" {...props} />,
      table: ({node: _node, ...props}) => <div className="nw-scrollbar overflow-x-auto rounded-lg border border-[var(--line-soft)]"><table className="w-full text-xs" {...props} /></div>,
      thead: ({node: _node, ...props}) => <thead className="bg-[var(--mauve-3)]" {...props} />,
      th: ({node: _node, ...props}) => <th className="px-2 py-1 text-start" {...props} />,
      td: ({node: _node, ...props}) => <td className="border-t border-[var(--line-soft)] px-2 py-1" {...props} />,
    }}>{content}</Markdown>
  </div>;
}
