"use client"

import { useState } from "react"
import { CheckCircle2, RefreshCw, XCircle } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { QueryError } from "@/components/ui/query-error"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { TogglePill } from "@/components/ui/toggle-pill"

import { type MonitoringSummary, type TimeRange, useMonitoring } from "./api"
import { formatCount, formatDuration, formatTime } from "./format"
import { type Column, StackedColumns } from "./stacked-columns"

const RANGES: { value: TimeRange; label: string }[] = [
  { value: "24h", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
]

const STEP_NAMES: Record<string, string> = {
  rewrite: "Understanding the question",
  search: "Searching",
  rerank: "Ranking matches",
  web: "Web search",
  context: "Preparing context",
  generate: "Writing the answer",
}

const CALL_TYPES: Record<string, string> = { llm: "Language model", embedding: "Embedding", rerank: "Reranker" }

const stepName = (step: string) => STEP_NAMES[step] ?? step

export function MonitoringTab() {
  const [range, setRange] = useState<TimeRange>("24h")
  const { data, error, isLoading, isFetching, isPlaceholderData, refetch } = useMonitoring(range)

  return (
    <div className="flex flex-col gap-4 pt-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="group" aria-label="Time range" className="flex flex-wrap gap-2">
          {RANGES.map((option) => (
            <TogglePill
              key={option.value}
              type="button"
              active={range === option.value}
              aria-pressed={range === option.value}
              onClick={() => setRange(option.value)}
            >
              {option.label}
            </TogglePill>
          ))}
        </div>
        <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
          <RefreshCw className={`size-3.5 ${isFetching ? "animate-spin" : ""}`} aria-hidden="true" />
          Refresh
        </Button>
      </div>

      {error ? <QueryError error={error} fallback="Could not load monitoring data." /> : null}

      {data ? (
        <div className={`flex flex-col gap-4 transition-opacity ${isPlaceholderData ? "opacity-60" : ""}`}>
          <Dashboard data={data} />
        </div>
      ) : isLoading ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-56 w-full" />
        </div>
      ) : null}
    </div>
  )
}

function Dashboard({ data }: { data: MonitoringSummary }) {
  const { questions, models } = data
  const input = models.reduce((sum, model) => sum + model.input_tokens, 0)
  const output = models.reduce((sum, model) => sum + model.output_tokens, 0)

  const columns = (values: (slot: MonitoringSummary["timeline"][number]) => number[]): Column[] =>
    data.timeline.map((slot) => {
      const start = new Date(slot.start)
      const day = start.toLocaleDateString(undefined, { month: "short", day: "numeric" })
      const time = start.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
      // Just the hour on the axis ("4 PM"): neighbouring labels need the room.
      const hour = start.toLocaleTimeString(undefined, { hour: "numeric" })
      return data.bucket === "hour"
        ? { label: hour, title: `${day}, ${time}`, values: values(slot) }
        : { label: day, title: day, values: values(slot) }
    })

  return (
    <>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat
          label="Questions"
          value={formatCount(questions.total)}
          detail={questions.failed > 0 ? `${questions.failed} failed` : "none failed"}
        />
        <Stat
          label="Typical answer time"
          value={formatDuration(questions.median_ms)}
          detail={`95% within ${formatDuration(questions.p95_ms)}`}
        />
        <Stat
          label="First words after"
          value={formatDuration(questions.median_first_token_ms)}
          detail="typical wait"
        />
        <Stat
          label="Tokens"
          value={formatCount(input + output)}
          detail={`${formatCount(input)} in · ${formatCount(output)} out`}
        />
        <Stat
          label="Errors"
          value={formatCount(data.error_count)}
          detail="questions, model calls, indexing"
        />
      </dl>

      {/* Side by side only where each chart has room for its axis. */}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardContent>
            <StackedColumns
              title="Questions"
              emptyMessage="No questions recorded in this period."
              series={[
                { name: "Answered", color: "var(--viz-1)" },
                { name: "Failed", color: "var(--viz-critical)" },
              ]}
              columns={columns((slot) => [slot.answered, slot.failed])}
            />
          </CardContent>
        </Card>
        <Card>
          <CardContent>
            <StackedColumns
              title="Tokens"
              emptyMessage="No tokens used in this period."
              series={[
                { name: "Language model", color: "var(--viz-1)" },
                { name: "Embedding", color: "var(--viz-2)" },
                { name: "Reranker", color: "var(--viz-3)" },
              ]}
              columns={columns((slot) => [slot.llm_tokens, slot.embedding_tokens, slot.rerank_tokens])}
            />
          </CardContent>
        </Card>
      </div>

      <StepTimes steps={data.steps} />

      <Section title="Models" description="Embedding and reranker tokens are estimated from the text sent.">
        {models.length === 0 ? (
          <Empty>No model calls in this period.</Empty>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead className="text-right">Calls</TableHead>
                <TableHead className="text-right">Errors</TableHead>
                <TableHead className="text-right">Typical time</TableHead>
                <TableHead className="text-right">Tokens in</TableHead>
                <TableHead className="text-right">Tokens out</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody className="tabular-nums">
              {models.map((model) => (
                <TableRow key={`${model.call_type}|${model.provider}|${model.model}`}>
                  <TableCell>
                    <p className="font-medium text-foreground">{model.model}</p>
                    <p className="text-xs text-muted-foreground">
                      {CALL_TYPES[model.call_type] ?? model.call_type} · {model.provider}
                    </p>
                  </TableCell>
                  <TableCell className="text-right">{formatCount(model.calls)}</TableCell>
                  <TableCell className={`text-right ${model.errors > 0 ? "font-semibold text-destructive" : ""}`}>
                    {formatCount(model.errors)}
                  </TableCell>
                  <TableCell className="text-right">{formatDuration(model.median_ms)}</TableCell>
                  <TableCell className="text-right">{formatCount(model.input_tokens)}</TableCell>
                  <TableCell className="text-right">{formatCount(model.output_tokens)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>

      <Section
        title="Recent questions"
        description="Timings only - what people asked isn't shown. Recorded since monitoring was added."
      >
        {data.recent_questions.length === 0 ? (
          <Empty>No questions recorded in this period.</Empty>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>When</TableHead>
                <TableHead>Result</TableHead>
                <TableHead className="text-right">Total</TableHead>
                <TableHead>Slowest step</TableHead>
                <TableHead className="text-right">Sources cited</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.recent_questions.map((question) => {
                const slowest = Object.entries(question.steps).sort((a, b) => b[1] - a[1])[0]
                return (
                  <TableRow key={question.id}>
                    <TableCell className="whitespace-nowrap">{formatTime(question.created_at)}</TableCell>
                    <TableCell>
                      <Result success={question.success} detail={question.llm_model} />
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{formatDuration(question.total_ms)}</TableCell>
                    <TableCell title={Object.entries(question.steps).map(([step, ms]) => `${stepName(step)}: ${formatDuration(ms)}`).join("\n")}>
                      {slowest ? `${stepName(slowest[0])} (${formatDuration(slowest[1])})` : "–"}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {question.retrieved === null ? "–" : `${question.cited ?? 0} of ${question.retrieved}`}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        )}
      </Section>

      <Section
        title="Document indexing"
        description={
          Object.entries(data.documents_by_status)
            .map(([status, count]) => `${count} ${status.replace("_", " ")}`)
            .join(" · ") || "No documents yet."
        }
      >
        {data.recent_indexing.length === 0 ? (
          <Empty>No documents were indexed in this period.</Empty>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>When</TableHead>
                <TableHead>Document</TableHead>
                <TableHead>Result</TableHead>
                <TableHead className="text-right">Time taken</TableHead>
                <TableHead className="text-right">Chunks</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.recent_indexing.map((run, index) => (
                <TableRow key={`${run.created_at}-${index}`}>
                  <TableCell className="whitespace-nowrap">{formatTime(run.created_at)}</TableCell>
                  <TableCell className="max-w-64 truncate">{run.document ?? "Removed document"}</TableCell>
                  <TableCell>
                    <Result success={run.success} detail={run.parser} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{formatDuration(run.duration_ms)}</TableCell>
                  <TableCell className="text-right tabular-nums">{run.chunk_count ?? "–"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>

      <Section
        title="Errors"
        description={
          data.error_count > data.errors.length
            ? `The latest ${data.errors.length} of ${data.error_count}.`
            : "Everything that failed in this period."
        }
      >
        {data.errors.length === 0 ? (
          <Empty>Nothing failed.</Empty>
        ) : (
          <ul className="flex flex-col divide-y divide-border/60 rounded-xl border border-border text-sm">
            {data.errors.map((item, index) => (
              <li key={`${item.created_at}-${index}`} className="flex flex-col gap-0.5 px-4 py-2.5">
                <p className="text-xs text-muted-foreground">
                  {formatTime(item.created_at)} · {item.source}
                  {item.subject ? ` · ${item.subject}` : ""}
                </p>
                <p className="break-words text-foreground">{item.message ?? "No detail recorded."}</p>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  )
}

function Stat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="rounded-xl border border-border bg-card px-4 py-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tracking-tight text-foreground">{value}</dd>
      <dd className="mt-0.5 text-xs text-muted-foreground">{detail}</dd>
    </div>
  )
}

/** Where a question's time goes: one bar per step, in the order they run. */
function StepTimes({ steps }: { steps: MonitoringSummary["steps"] }) {
  const longest = Math.max(...steps.map((step) => step.median_ms), 1)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Where the time goes</CardTitle>
        <CardDescription>Typical (median) time of each step of answering a question.</CardDescription>
      </CardHeader>
      <CardContent>
        {steps.length === 0 ? (
          <Empty>No questions recorded in this period.</Empty>
        ) : (
          <ul className="flex flex-col gap-2.5">
            {steps.map((step) => (
              <li key={step.step} className="grid grid-cols-[minmax(0,11rem)_1fr] items-center gap-x-3 gap-y-1 text-sm sm:grid-cols-[minmax(0,13rem)_1fr_11rem]">
                <span className="truncate text-foreground">{stepName(step.step)}</span>
                <span aria-hidden="true" className="block h-3">
                  <span
                    className="block h-full min-w-0.5 rounded-r"
                    style={{ width: `${(step.median_ms / longest) * 100}%`, background: "var(--viz-1)" }}
                  />
                </span>
                <span className="col-start-2 tabular-nums sm:col-start-3 sm:text-right">
                  <span className="font-semibold text-foreground">{formatDuration(step.median_ms)}</span>{" "}
                  <span className="text-xs text-muted-foreground">95%: {formatDuration(step.p95_ms)}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function Section({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

/** Icon and word: never colour alone. */
function Result({ success, detail }: { success: boolean; detail: string | null }) {
  const Icon = success ? CheckCircle2 : XCircle
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <Icon
        aria-hidden="true"
        className={`size-3.5 ${success ? "text-emerald-600 dark:text-emerald-400" : "text-destructive"}`}
      />
      {success ? "Succeeded" : "Failed"}
      {detail ? <span className="text-xs text-muted-foreground">{detail}</span> : null}
    </span>
  )
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-muted-foreground">{children}</p>
}
