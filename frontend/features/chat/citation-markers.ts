/** Turns an answer's "[2]" markers into links the thread can render as buttons.
 * Reads them with the same rule as the backend (services/citation_markers.py):
 * code is left alone, as are "args[1]" and Markdown links. */

export const SOURCE_HREF = "#source-"

const MARKER = /(?<![A-Za-z0-9_])\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]/g

// The parts of a Markdown syntax tree used here.
interface Node {
  type: string
  value?: string
  url?: string
  children?: Node[]
}

function splitText(text: string, refs: ReadonlySet<number>): Node[] {
  const nodes: Node[] = []
  let copied = 0
  for (const match of text.matchAll(MARKER)) {
    const numbers = match[1].split(",").map((part) => Number(part.trim()))
    // A number no passage has stays as written.
    if (!numbers.every((number) => refs.has(number))) continue
    if (match.index > copied) nodes.push({ type: "text", value: text.slice(copied, match.index) })
    for (const number of numbers) {
      nodes.push({
        type: "link",
        url: `${SOURCE_HREF}${number}`,
        children: [{ type: "text", value: String(number) }],
      })
    }
    copied = match.index + match[0].length
  }
  if (copied === 0) return [{ type: "text", value: text }]
  if (copied < text.length) nodes.push({ type: "text", value: text.slice(copied) })
  return nodes
}

/** A remark plugin. Code nodes hold no text children, so they are never touched. */
export function remarkCitations(refs: ReadonlySet<number>) {
  function walk(node: Node) {
    if (!node.children || node.type === "link" || node.type === "linkReference") return
    node.children = node.children.flatMap((child) => {
      if (child.type === "text") return splitText(child.value ?? "", refs)
      walk(child)
      return [child]
    })
  }
  return () => (tree: unknown) => walk(tree as Node)
}
