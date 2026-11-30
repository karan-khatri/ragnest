import { LogoMark, Wordmark } from "@/components/brand/logo"

export function AuthPageShell({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <main className="grid min-h-svh lg:grid-cols-[1.05fr_1fr]">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-primary p-12 text-primary-foreground lg:flex">
        <Wordmark className="text-primary-foreground [&_svg]:drop-shadow-sm" />

        <div className="max-w-md">
          <h2 className="font-serif text-4xl leading-[1.15] font-medium tracking-tight text-balance">
            Ask your documents. Get the page number with the answer.
          </h2>

          <figure className="mt-10 rounded-2xl bg-white/10 p-5 ring-1 ring-white/15 backdrop-blur-sm">
            <p className="text-sm text-primary-foreground/70">How do I run only the failing tests?</p>
            <p className="mt-3 font-serif text-[17px] leading-relaxed">
              Re-run just the failed cases with the rerun option, then fix them one at a time.
            </p>
            <span className="mt-4 inline-flex items-center gap-2 rounded-xl bg-white px-2.5 py-1.5 text-xs text-foreground">
              <span className="font-medium">Testing Handbook</span>
              <span className="rounded-md bg-mark px-1.5 py-0.5 text-[11px] leading-none font-semibold text-mark-foreground">
                p. 219
              </span>
            </span>
          </figure>
        </div>

        <p className="text-sm text-primary-foreground/60">Your documents stay in your workspace.</p>
      </aside>

      <div className="flex flex-col items-center justify-center px-6 py-12">
        <LogoMark className="mb-8 size-10 lg:hidden" />
        {children}
      </div>
    </main>
  )
}
