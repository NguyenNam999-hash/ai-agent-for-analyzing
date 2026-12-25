import { ArrowRight } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { authApi } from '../api/client';
import { ApiError, networkErrorMessage } from '../api/http';
import { AuthLayout } from '../components/layout/AuthLayout';
import { Alert } from '../components/ui/Alert';
import { Button } from '../components/ui/Button';
import { InputField } from '../components/ui/InputField';
import { PasswordChecklist } from '../components/ui/PasswordChecklist';
import { safeNextPath } from '../utils/navigation';
import {
  USERNAME_HELP,
  validateEmail,
  validatePassword,
  validateUsername,
} from '../utils/validation';

interface SignupFieldErrors {
  email?: string;
  username?: string;
  password?: string;
  confirmPassword?: string;
}

const API_FIELD_MAP: Record<string, keyof SignupFieldErrors> = {
  email: 'email',
  username: 'username',
  password: 'password',
  confirm_password: 'confirmPassword',
};

function validateSignup(values: {
  email: string;
  username: string;
  password: string;
  confirmPassword: string;
}): SignupFieldErrors {
  const confirmError = !values.confirmPassword
    ? 'Please confirm your password.'
    : values.confirmPassword !== values.password
      ? 'Passwords do not match.'
      : '';
  return {
    email: validateEmail(values.email),
    username: validateUsername(values.username.trim()),
    password: validatePassword(values.password),
    confirmPassword: confirmError,
  };
}

export function SignupPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const next = safeNextPath(searchParams.get('next'));

  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [errors, setErrors] = useState<SignupFieldErrors>({});
  const [formError, setFormError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const clearFieldError = (field: keyof SignupFieldErrors) => {
    setErrors((current) => ({ ...current, [field]: undefined }));
    setFormError('');
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextErrors = validateSignup({ email, username, password, confirmPassword });
    setErrors(nextErrors);
    setFormError('');
    if (Object.values(nextErrors).some(Boolean)) {
      return;
    }

    setSubmitting(true);
    try {
      await authApi.signup({
        email: email.trim().toLowerCase(),
        username: username.trim().toLowerCase(),
        password,
        confirm_password: confirmPassword,
      });
      const destination = next ? `/login?next=${encodeURIComponent(next)}` : '/login';
      navigate(destination, {
        replace: true,
        state: { email: email.trim().toLowerCase(), notice: 'account-created' },
      });
    } catch (error) {
      if (error instanceof ApiError) {
        const mapped: SignupFieldErrors = {};
        for (const [apiField, message] of Object.entries(error.fields)) {
          const localField = API_FIELD_MAP[apiField];
          if (localField) {
            mapped[localField] = message;
          }
        }
        if (Object.keys(mapped).length > 0) {
          setErrors((current) => ({ ...current, ...mapped }));
        } else {
          setFormError(error.message);
        }
      } else {
        setFormError(networkErrorMessage());
      }
      setSubmitting(false);
    }
  };

  const loginHref = next ? `/login?next=${encodeURIComponent(next)}` : '/login';

  return (
    <AuthLayout>
      <div className="auth-form-head">
        <p className="eyebrow">Create your account</p>
        <h2 className="auth-form-title">Start with a clean slate</h2>
        <p className="auth-form-subtitle">
          New accounts join as a <strong>manager</strong>. You can change your password any time.
        </p>
      </div>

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
            clearFieldError('email');
          }}
          error={errors.email}
          placeholder="name@example.com"
          autoComplete="email"
          inputMode="email"
          autoFocus
          required
        />
        <InputField
          label="Username"
          name="username"
          value={username}
          onChange={(value) => {
            setUsername(value);
            clearFieldError('username');
          }}
          error={errors.username}
          hint={USERNAME_HELP}
          placeholder="example_user"
          autoComplete="username"
          required
        />
        <div className="field-with-checklist">
          <InputField
            label="Password"
            name="password"
            type="password"
            value={password}
            onChange={(value) => {
              setPassword(value);
              clearFieldError('password');
              clearFieldError('confirmPassword');
            }}
            error={errors.password}
            placeholder="At least 12 characters"
            autoComplete="new-password"
            revealable
            required
          />
          <PasswordChecklist value={password} />
        </div>
        <InputField
          label="Confirm password"
          name="confirm_password"
          type="password"
          value={confirmPassword}
          onChange={(value) => {
            setConfirmPassword(value);
            clearFieldError('confirmPassword');
          }}
          error={errors.confirmPassword}
          placeholder="Repeat your password"
          autoComplete="new-password"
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
          {submitting ? 'Creating account…' : 'Create account'}
        </Button>
      </form>

      <p className="auth-switch">
        Already have an account? <Link to={loginHref}>Sign in</Link>
      </p>
    </AuthLayout>
  );
}
