import { describe, expect, it } from "vitest"

import { escapeHtml, findHighlightedItems } from "./highlight"

// A page as PDF.js reports it: one item per line or fragment.
const PAGE = [
  "Chapter 4",
  "To create a new project, run the arche-",
  "type goal and answer the prompts it shows.",
  "mvn archetype:generate -DgroupId=com.example",
  "An unrelated closing remark about something else.",
]

const marked = (passage: string, items = PAGE) =>
  [...findHighlightedItems(items, [passage])].sort((a, b) => a - b)

describe("findHighlightedItems", () => {
  it("marks the lines a passage covers, across line breaks and hyphens", () => {
    expect(marked("To create a new project, run the archetype goal and answer the prompts it shows.")).toEqual([
      1, 2,
    ])
  })

  it("still marks the surviving stretches when the passage was cleaned up differently", () => {
    const passage =
      "Intro words that are not on the page at all. mvn archetype:generate -DgroupId=com.example then more"

    expect(marked(passage)).toEqual([3])
  })

  it("ignores case, punctuation and ligatures", () => {
    expect(marked("configure the first workflow", ["Configure the ﬁrst “work-flow”!"])).toEqual([0])
  })

  it("matches a passage shorter than one run of words", () => {
    expect(marked("unrelated closing remark")).toEqual([4])
  })

  it("marks nothing for text that is too short to mean anything, or absent", () => {
    expect(marked("the")).toEqual([])
    expect(marked("completely different words that appear nowhere here")).toEqual([])
    expect(marked("")).toEqual([])
  })

  it("marks every passage given", () => {
    const found = findHighlightedItems(PAGE, ["unrelated closing remark", "mvn archetype:generate -DgroupId"])

    expect([...found].sort((a, b) => a - b)).toEqual([3, 4])
  })
})

describe("escapeHtml", () => {
  it("neutralises markup found in a PDF's text", () => {
    expect(escapeHtml(`<img src=x onerror="a('b')"> & more`)).toBe(
      "&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt; &amp; more",
    )
  })
})
