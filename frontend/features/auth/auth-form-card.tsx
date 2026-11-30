import { Alert } from "@/components/ui/alert"

interface AuthFormCardProps {
  title: string
  description: string
  error: string | null
  children: React.ReactNode
  footer: React.ReactNode
}

/** The bordered card shell (header + error alert + form slot) shared by
 * login and register - the two pages differ only in their fields. */
export function AuthFormCard({ title, description, error, children, footer }: AuthFormCardProps) {
  return (
    <div className="w-full max-w-sm">
      <div className="rounded-3xl border border-border bg-card p-8 shadow-[0_8px_30px_-12px_oklch(0.2_0.03_250/0.18)]">
        <header className="mb-7 flex flex-col gap-1.5">
          <h1 className="font-serif text-3xl font-medium tracking-tight text-card-foreground text-balance">
            {title}
          </h1>
          <p className="text-sm leading-relaxed text-muted-foreground text-pretty">{description}</p>
        </header>

        {error ? <Alert className="mb-4">{error}</Alert> : null}

        {children}
      </div>

      <p className="mt-6 text-center text-sm text-muted-foreground">{footer}</p>
    </div>
  )
}
