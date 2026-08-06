import "@testing-library/jest-dom/vitest"
import { cleanup } from "@testing-library/react"
import { afterEach } from "vitest"

// jsdom doesn't implement PointerEvent - Base UI's interactive components
// (Switch, Slider, Select's pointer-driven parts) construct one internally
// on click/press, which throws "is not a constructor" under jsdom without
// this. A minimal MouseEvent-based polyfill is enough for testing-library's
// synthetic click/pointer events; this isn't a real browser's PointerEvent.
if (window.PointerEvent === undefined) {
  class PointerEventPolyfill extends MouseEvent {
    pointerId?: number
    pointerType?: string
    isPrimary?: boolean

    constructor(type: string, params: PointerEventInit = {}) {
      super(type, params)
      this.pointerId = params.pointerId
      this.pointerType = params.pointerType
      this.isPrimary = params.isPrimary
    }
  }
  window.PointerEvent = PointerEventPolyfill as unknown as typeof PointerEvent
}

afterEach(() => {
  cleanup()
})
