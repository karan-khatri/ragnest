export function AuthPageShell({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <main className="flex min-h-svh flex-col items-center justify-center px-6 py-12">
      <div className="mb-8 flex items-center gap-2.5">
        <span
          className="flex size-8 items-center justify-center rounded-md bg-primary text-primary-foreground"
          aria-hidden="true"
        >
          <LogoMark className="size-4" />
        </span>
        <span className="text-base font-semibold tracking-tight text-foreground">RagNest</span>
      </div>

      {children}
    </main>
  )
}

function LogoMark({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M4 6c0-1.1 3.6-2 8-2s8 .9 8 2-3.6 2-8 2-8-.9-8-2Z" />
      <path d="M4 6v6c0 1.1 3.6 2 8 2s8-.9 8-2V6" />
      <path d="M4 12v6c0 1.1 3.6 2 8 2s8-.9 8-2v-6" />
    </svg>
  )
}
