import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const pushMock = vi.fn()
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}))

const loginMock = vi.fn()
vi.mock("./api", () => ({
  login: (...args: unknown[]) => loginMock(...args),
}))

// eslint-disable-next-line import/first
import { LoginForm } from "./login-form"

describe("LoginForm", () => {
  beforeEach(() => {
    pushMock.mockClear()
    loginMock.mockReset()
  })

  it("submits credentials and redirects to /chat on success", async () => {
    loginMock.mockResolvedValueOnce(undefined)
    const user = userEvent.setup()
    render(<LoginForm />)

    await user.type(screen.getByLabelText(/email/i), "test@example.com")
    await user.type(screen.getByLabelText("Password", { exact: true }), "supersecret1")
    await user.click(screen.getByRole("button", { name: /sign in/i }))

    await waitFor(() =>
      expect(loginMock).toHaveBeenCalledWith("test@example.com", "supersecret1"),
    )
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/chat"))
  })

  it("shows an inline error on failed login instead of redirecting", async () => {
    loginMock.mockRejectedValueOnce(new Error("Invalid email or password"))
    const user = userEvent.setup()
    render(<LoginForm />)

    await user.type(screen.getByLabelText(/email/i), "test@example.com")
    await user.type(screen.getByLabelText("Password", { exact: true }), "wrong-password")
    await user.click(screen.getByRole("button", { name: /sign in/i }))

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password")
    expect(pushMock).not.toHaveBeenCalled()
  })
})
