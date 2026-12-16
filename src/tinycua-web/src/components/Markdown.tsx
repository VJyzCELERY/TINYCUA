import ReactMarkdown, { type Components } from 'react-markdown'
import rehypeHighlight from 'rehype-highlight'
import remarkGfm from 'remark-gfm'
import { markAgentIds, WHOLE_AGENT_ID } from '../state/agentIds'
import { AgentChip } from './AgentRef'
import { useAgentLinks } from './agentLinksContext'

const remarkPlugins = [remarkGfm]
const rehypePlugins = [rehypeHighlight]

/** Inline code that is exactly an agent id renders as an agent chip. */
const components: Components = {
  code({ children, ...props }) {
    if (typeof children === 'string' && WHOLE_AGENT_ID.test(children)) return <AgentChip id={children} />
    return <code {...props}>{children}</code>
  },
}

/** Render untrusted markdown (raw HTML is not interpreted) with code highlighting.
 * Inside an AgentLinks provider, agent ids become chips that open the agent. */
export function Markdown({ text }: { text: string }) {
  const links = useAgentLinks() !== null
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins}
        components={links ? components : undefined}
      >
        {links ? markAgentIds(text) : text}
      </ReactMarkdown>
    </div>
  )
}
