import { AuthPageShell } from "@/features/auth/auth-page-shell"
import { RegisterForm } from "@/features/auth/register-form"

export default function RegisterPage() {
  return (
    <AuthPageShell>
      <RegisterForm />
    </AuthPageShell>
  )
}
