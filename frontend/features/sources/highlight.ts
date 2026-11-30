/** Finding a retrieved passage in a PDF page's text, so it can be marked. */

// Letters and digits that must appear together for a stretch of the page to
// count: a handful of ordinary words, or one or two long identifiers.
const RUN_LENGTH = 24
// A whole passage shorter than a run still counts, down to this: anything
// shorter is too common to mean anything.
const MIN_PASSAGE_LENGTH = 12

// The passage was extracted and cleaned separately from the page text, so
// spacing, punctuation, ligatures and line-end hyphens differ between the two.
// Only letters and digits are compared.
function normalize(text: string): string {
  return text.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "")
}

/** Overlapping runs of consecutive words, one starting at each word. */
function runsOf(words: readonly string[]): string[] {
  const runs: string[] = []
  for (let start = 0; start < words.length; start++) {
    let run = ""
    for (let i = start; i < words.length && run.length < RUN_LENGTH; i++) run += words[i]
    const wholePassage = start === 0 && run.length >= MIN_PASSAGE_LENGTH
    if (run.length >= RUN_LENGTH || wholePassage) runs.push(run)
    if (run.length < RUN_LENGTH) break // every later run is shorter still
  }
  return runs
}

/** The indices of the page's text items that belong to any of the passages.
 * A passage is matched in short runs of words, so the parts that survived
 * clean-up are marked even where the rest differs. */
export function findHighlightedItems(
  items: readonly string[],
  passages: readonly string[],
): Set<number> {
  let page = ""
  const owner: number[] = [] // for each character of `page`, the item it came from
  items.forEach((item, index) => {
    const text = normalize(item)
    page += text
    for (let i = 0; i < text.length; i++) owner.push(index)
  })

  const found = new Set<number>()
  for (const passage of passages) {
    const words = passage.split(/\s+/).map(normalize).filter(Boolean)
    for (const run of runsOf(words)) {
      for (let at = page.indexOf(run); at !== -1; at = page.indexOf(run, at + 1)) {
        for (let i = at; i < at + run.length; i++) found.add(owner[i])
      }
    }
  }
  return found
}

const HTML_ENTITIES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
}

/** The text layer takes HTML, and a PDF's text is untrusted. */
export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (character) => HTML_ENTITIES[character])
}
