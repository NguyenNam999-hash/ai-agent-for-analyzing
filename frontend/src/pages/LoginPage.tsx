import { ArrowRight } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiError, networkErrorMessage } from '../api/http';
import { useAuth } from '../auth/AuthProvider';
import { AuthLayout } from '../components/layout/AuthLayout';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { InputField } from '../components/ui/InputField';
import { safeNextPath } from '../utils/navigation';
import { validateEmail, validateRequired } from '../utils/validation';

interface LoginErrors {
  email?: string;
  password?: string;
}

interface LoginLocationState {
  email?: string;
  notice?: string;
}

const NOTICES: Record<string, { title: string; text: string }> = {
  'account-created': {
    title: 'Account created',
    text: 'Sign in with your new credentials to open your workspace.',
  },
  'signed-out': {
    title: 'Signed out',
    text: 'Your session ended. Sign in again when you are ready.',
  },
  'password-changed': {
    title: 'Password changed',
    text: 'Every session was signed out. Sign in again with your new password.',
  },
};

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const locationState = (location.state ?? null) as LoginLocationState | null;
  const next = safeNextPath(searchParams.get('next'));
  const notice = NOTICES[locationState?.notice ?? searchParams.get('notice') ?? ''];

  const [email, setEmail] = useState(locationState?.email ?? '');
  const [password, setPassword] = useState('');
  const [errors, setErrors] = useState<LoginErrors>({});
  const [formError, setFormError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextErrors: LoginErrors = {
      email: validateEmail(email),
      password: validateRequired(password, 'Password'),
    };
    setErrors(nextErrors);
    setFormError('');
    if (nextErrors.email || nextErrors.password) {
      return;
    }

    setSubmitting(true);
    try {
      await login(email.trim().toLowerCase(), password);
      navigate(next ?? '/dashboard', { replace: true });
    } catch (error) {
      setFormError(error instanceof ApiError ? error.message : networkErrorMessage());
      setSubmitting(false);
    }
  };

  const signupHref = next ? `/signup?next=${encodeURIComponent(next)}` : '/signup';

  return (
    <AuthLayout>
      <div className="auth-form-head">
        <p className="eyebrow">Welcome back</p>
        <h2 className="auth-form-title">Sign in to Lattice</h2>
        <p className="auth-form-subtitle">Use the email and password you registered with.</p>
      </div>

      {notice ? (
        <Alert variant="success" title={notice.title} className="auth-alert">
          {notice.text}
        </Alert>
      ) : null}

      {formError ? (
        <Alert variant="error" className="auth-alert">
          {formError}
        </Alert>
      ) : null}

      <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
        <InputField
          label="Email"
          name="email"
          type="email"
          value={email}
          onChange={(value) => {
            setEmail(value);
            setErrors((current) => ({ ...current, email: undefined }));
            setFormError('');
          }}
          error={errors.email}
          placeholder="name@example.com"
          autoComplete="email"
          inputMode="email"
          autoFocus={!email}
          required
        />
        <InputField
          label="Password"
          name="password"
          type="password"
          value={password}
          onChange={(value) => {
            setPassword(value);
            setErrors((current) => ({ ...current, password: undefined }));
            setFormError('');
          }}
          error={errors.password}
          placeholder="Your password"
          autoComplete="current-password"
          revealable
          required
        />
        <Button
          type="submit"
          size="lg"
          fullWidth
          loading={submitting}
          iconAfter={<ArrowRight size={18} aria-hidden="true" />}
        >
          {submitting ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>

      <p className="auth-switch">
        New to Lattice? <Link to={signupHref}>Create an account</Link>
      </p>
    </AuthLayout>
  );
}
