"use client"

// Browser only (PDF.js needs the DOM): load through next/dynamic with ssr off.

import "react-pdf/dist/Page/TextLayer.css"

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { ChevronLeft, ChevronRight, LocateFixed, ZoomIn, ZoomOut } from "lucide-react"
import { Document, Page, pdfjs } from "react-pdf"

import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"

import { escapeHtml, findHighlightedItems } from "./highlight"
import type { SourceTarget } from "./types"

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString()

const DOCUMENT_OPTIONS = {
  // Copied into public/ by scripts/copy-pdfjs-assets.mjs. Without them some
  // fonts and image formats don't draw.
  cMapUrl: "/pdfjs/cmaps/",
  standardFontDataUrl: "/pdfjs/standard_fonts/",
  wasmUrl: "/pdfjs/wasm/",
  // Fetch only the parts of the file that the pages on screen need. Besides
  // being quicker for a large book, whole-file downloads from the local S3
  // emulator can corrupt the browser's connection, failing the next request.
  disableStream: true,
  disableAutoFetch: true,
  rangeChunkSize: 256 * 1024,
}
// Pages drawn either side of the current one; the rest are blank space, so a
// book of hundreds of pages stays quick.
const RENDER_RADIUS = 3
// A passage can run on past the page it starts on.
const PASSAGE_PAGES = 3
const ZOOM_STEPS = [0.6, 0.8, 1, 1.25, 1.5, 2, 2.5]
const SIDE_PADDING = 32
const NO_PASSAGES: string[] = []

interface LoadedDocument {
  pages: number
  /** Height over width of the cited page, used to size pages not yet drawn. */
  ratio: number
  labels: string[] | null
}

export function PdfReader({ url, target }: { readonly url: string; readonly target: SourceTarget }) {
  const scroller = useRef<HTMLDivElement>(null)
  const [document_, setDocument] = useState<LoadedDocument | null>(null)
  const [currentPage, setCurrentPage] = useState(target.page)
  const [zoom, setZoom] = useState(1)
  const [containerWidth, setContainerWidth] = useState(0)
  const [draft, setDraft] = useState<string | null>(null)
  const currentRef = useRef(target.page)
  // The page whose marked text should be scrolled to once it has been drawn.
  const awaitingMark = useRef<number | null>(null)

  const pageWidth = containerWidth > 0 ? Math.max(containerWidth - SIDE_PADDING, 200) * zoom : 0
  const ready = document_ !== null && pageWidth > 0

  const pageElement = useCallback(
    (page: number) => scroller.current?.querySelector<HTMLElement>(`[data-page="${page}"]`) ?? null,
    [],
  )

  const goToPage = useCallback(
    (page: number) => {
      currentRef.current = page
      setCurrentPage(page)
      const element = pageElement(page)
      if (scroller.current && element) scroller.current.scrollTop = element.offsetTop
    },
    [pageElement],
  )

  /** Brings the first marked line into view, if its page is drawn. */
  const scrollToMark = useCallback(() => {
    const page = awaitingMark.current
    const container = scroller.current
    if (page === null || !container) return
    const mark = pageElement(page)?.querySelector("mark")
    if (!mark) return
    awaitingMark.current = null
    const offset = mark.getBoundingClientRect().top - container.getBoundingClientRect().top
    container.scrollTop += offset - container.clientHeight / 4
  }, [pageElement])

  useLayoutEffect(() => {
    const element = scroller.current
    if (!element) return
    const measure = () => setContainerWidth(element.clientWidth)
    measure()
    if (typeof ResizeObserver === "undefined") return
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Opening a source: go to its page, then to the marked text on it.
  useEffect(() => {
    if (!ready) return
    awaitingMark.current = target.page
    goToPage(Math.min(target.page, document_.pages))
    scrollToMark()
    // Only a newly chosen source (or the document becoming ready) moves the reader.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target, ready])

  // A new width changes every page's height: stay on the same page.
  useLayoutEffect(() => {
    if (ready) goToPage(currentRef.current)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageWidth])

  function handleScroll() {
    const container = scroller.current
    if (!container || !document_) return
    // The current page is the last one starting above the upper third.
    const line = container.scrollTop + container.clientHeight / 3
    let low = 1
    let high = document_.pages
    while (low < high) {
      const middle = Math.ceil((low + high) / 2)
      if ((pageElement(middle)?.offsetTop ?? 0) <= line) low = middle
      else high = middle - 1
    }
    if (low !== currentRef.current) {
      currentRef.current = low
      setCurrentPage(low)
    }
  }

  // Once the reader is moved by hand, don't pull it back to the passage.
  function stopFollowing() {
    awaitingMark.current = null
  }

  function submitPage() {
    const page = Number.parseInt(draft ?? "", 10)
    setDraft(null)
    if (!document_ || Number.isNaN(page)) return
    stopFollowing()
    goToPage(Math.min(Math.max(page, 1), document_.pages))
  }

  async function handleLoad(pdf: Parameters<NonNullable<React.ComponentProps<typeof Document>["onLoadSuccess"]>>[0]) {
    const first = await pdf.getPage(Math.min(target.page, pdf.numPages))
    const viewport = first.getViewport({ scale: 1 })
    const labels = await pdf.getPageLabels()
    setDocument({ pages: pdf.numPages, ratio: viewport.height / viewport.width, labels })
  }

  const label = document_?.labels?.[currentPage - 1]
  const zoomIndex = ZOOM_STEPS.indexOf(zoom)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-1.5">
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Previous page"
            disabled={!ready || currentPage <= 1}
            onClick={() => {
              stopFollowing()
              goToPage(currentPage - 1)
            }}
          >
            <ChevronLeft aria-hidden="true" />
          </Button>
          <input
            aria-label="Page number"
            inputMode="numeric"
            disabled={!ready}
            value={draft ?? String(currentPage)}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => draft !== null && submitPage()}
            onKeyDown={(e) => e.key === "Enter" && submitPage()}
            className="w-12 rounded-md border border-border bg-card px-1 py-0.5 text-center tabular-nums text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          />
          <span className="tabular-nums">of {document_?.pages ?? "…"}</span>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Next page"
            disabled={!ready || currentPage >= document_.pages}
            onClick={() => {
              stopFollowing()
              goToPage(currentPage + 1)
            }}
          >
            <ChevronRight aria-hidden="true" />
          </Button>
          {label && label !== String(currentPage) ? <span>printed p. {label}</span> : null}
        </div>

        <div className="flex items-center gap-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={!ready}
            onClick={() => {
              awaitingMark.current = target.page
              goToPage(target.page)
              scrollToMark()
            }}
          >
            <LocateFixed className="size-3.5" aria-hidden="true" />
            Go to source
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Zoom out"
            disabled={zoomIndex <= 0}
            onClick={() => setZoom(ZOOM_STEPS[zoomIndex - 1])}
          >
            <ZoomOut aria-hidden="true" />
          </Button>
          <span className="w-10 text-center text-xs tabular-nums text-muted-foreground">
            {Math.round(zoom * 100)}%
          </span>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Zoom in"
            disabled={zoomIndex >= ZOOM_STEPS.length - 1}
            onClick={() => setZoom(ZOOM_STEPS[zoomIndex + 1])}
          >
            <ZoomIn aria-hidden="true" />
          </Button>
        </div>
      </div>

      <div
        ref={scroller}
        onScroll={handleScroll}
        onWheel={stopFollowing}
        onPointerDown={stopFollowing}
        onTouchStart={stopFollowing}
        tabIndex={0}
        aria-label="Document pages"
        // `relative` makes each page's offsetTop relative to this box.
        className="relative min-h-0 flex-1 overflow-auto bg-muted/40 py-3"
      >
        <Document
          file={url}
          options={DOCUMENT_OPTIONS}
          onLoadSuccess={(pdf) => void handleLoad(pdf)}
          loading={<ReaderSkeleton />}
          error={
            <p role="alert" className="px-6 py-10 text-center text-sm text-muted-foreground">
              This PDF couldn&apos;t be loaded.
            </p>
          }
        >
          {ready ? (
            Array.from({ length: document_.pages }, (_, index) => {
              const page = index + 1
              const cited = page >= target.page && page < target.page + PASSAGE_PAGES
              return (
                <div
                  key={page}
                  data-page={page}
                  className="mx-auto mb-3 bg-white shadow-sm"
                  style={{ width: pageWidth, minHeight: pageWidth * document_.ratio }}
                >
                  {Math.abs(page - currentPage) <= RENDER_RADIUS ? (
                    <ReaderPage
                      pageNumber={page}
                      width={pageWidth}
                      passages={cited ? target.passages : NO_PASSAGES}
                      onTextDrawn={scrollToMark}
                    />
                  ) : null}
                </div>
              )
            })
          ) : (
            <ReaderSkeleton />
          )}
        </Document>
      </div>
    </div>
  )
}

function ReaderPage({
  pageNumber,
  width,
  passages,
  onTextDrawn,
}: {
  readonly pageNumber: number
  readonly width: number
  readonly passages: string[]
  readonly onTextDrawn: () => void
}) {
  const [items, setItems] = useState<string[] | null>(null)
  const highlighted = useMemo(
    () => (items && passages.length > 0 ? findHighlightedItems(items, passages) : new Set<number>()),
    [items, passages],
  )
  const renderText = useCallback(
    ({ str, itemIndex }: { str: string; itemIndex: number }) =>
      highlighted.has(itemIndex) ? `<mark>${escapeHtml(str)}</mark>` : escapeHtml(str),
    [highlighted],
  )

  return (
    <Page
      pageNumber={pageNumber}
      width={width}
      devicePixelRatio={Math.min(window.devicePixelRatio || 1, 2)}
      renderAnnotationLayer={false}
      customTextRenderer={renderText}
      onGetTextSuccess={({ items: found }) =>
        setItems(found.map((item) => ("str" in item ? item.str : "")))
      }
      onRenderTextLayerSuccess={onTextDrawn}
      loading={null}
    />
  )
}

function ReaderSkeleton() {
  return (
    <div role="status" aria-label="Loading document" className="mx-4">
      <Skeleton className="h-[70vh] w-full rounded-sm" />
    </div>
  )
}
