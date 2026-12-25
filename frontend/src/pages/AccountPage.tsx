import { CircleAlert, KeyRound, RefreshCw, ShieldCheck } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { accountApi } from '../api/client';
import { ApiError, networkErrorMessage } from '../api/http';
import type { Account } from '../api/types';
import { useAuth } from '../auth/AuthProvider';
import { Alert } from '../components/ui/Alert';
import { Avatar } from '../components/ui/Avatar';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { InputField } from '../components/ui/InputField';
import { PageHeader } from '../components/ui/PageHeader';
import { PasswordChecklist } from '../components/ui/PasswordChecklist';
import { Spinner } from '../components/ui/Spinner';
import { formatAccountDate, roleLabel } from '../utils/user';
import { validatePassword, validateRequired } from '../utils/validation';

interface PasswordForm {
  currentPassword: string;
  newPassword: string;
  confirmNewPassword: string;
}

interface PasswordErrors {
  currentPassword?: string;
  newPassword?: string;
  confirmNewPassword?: string;
}

const EMPTY_FORM: PasswordForm = { currentPassword: '', newPassword: '', confirmNewPassword: '' };

const API_FIELD_MAP: Record<string, keyof PasswordErrors> = {
  current_password: 'currentPassword',
  new_password: 'newPassword',
  confirm_new_password: 'confirmNewPassword',
};

function validatePasswordForm(form: PasswordForm): PasswordErrors {
  const confirmError = !form.confirmNewPassword
    ? 'Please confirm your new password.'
    : form.confirmNewPassword !== form.newPassword
      ? 'New passwords do not match.'
      : '';
  const reuseError =
    form.currentPassword && form.newPassword && form.currentPassword === form.newPassword
      ? 'New password must be different from your current password.'
      : '';
  return {
    currentPassword: validateRequired(form.currentPassword, 'Current password'),
    newPassword: validatePassword(form.newPassword) || reuseError,
    confirmNewPassword: confirmError,
  };
}

function ProfileSkeleton() {
  return (
    <div className="profile-skeleton" role="status" aria-label="Loading account information">
      <div className="skeleton skeleton--avatar" />
      <div className="profile-skeleton__lines">
        <div className="skeleton skeleton--line skeleton--wide" />
        <div className="skeleton skeleton--line" />
        <div className="skeleton skeleton--line skeleton--short" />
      </div>
    </div>
  );
}

export function AccountPage() {
  const navigate = useNavigate();
  const { clearSession } = useAuth();

  const [profile, setProfile] = useState<Account | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  const [form, setForm] = useState<PasswordForm>(EMPTY_FORM);
  const [errors, setErrors] = useState<PasswordErrors>({});
  const [formError, setFormError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const retryLoad = () => {
    setLoadingProfile(true);
    setLoadError('');
    setReloadKey((key) => key + 1);
  };

  // Always load account information from the API instead of cached login values.
  useEffect(() => {
    let cancelled = false;
    accountApi
      .getMe()
      .then((account) => {
        if (!cancelled) setProfile(account);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.status === 401) {
          // Refresh failed; the auth store is now unauthenticated and the guard redirects.
          return;
        }
        setLoadError(error instanceof ApiError ? error.message : networkErrorMessage());
      })
      .finally(() => {
        if (!cancelled) setLoadingProfile(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const updateField = (field: keyof PasswordForm, value: string) => {
    setForm((current) => ({ ...current, [field]: value }));
    setErrors((current) => ({ ...current, [field]: undefined }));
    setFormError('');
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextErrors = validatePasswordForm(form);
    setErrors(nextErrors);
    setFormError('');
    if (Object.values(nextErrors).some(Boolean)) {
      return;
    }

    setSubmitting(true);
    try {
      await accountApi.changePassword({
        current_password: form.currentPassword,
        new_password: form.newPassword,
        confirm_new_password: form.confirmNewPassword,
      });
      // The backend revoked every session. Clear the inputs, then local auth state.
      // The guard redirect carries the notice so login can explain what happened.
      setForm(EMPTY_FORM);
      clearSession('password-changed');
      navigate('/login?notice=password-changed', { replace: true });
    } catch (error) {
      if (error instanceof ApiError) {
        const mapped: PasswordErrors = {};
        for (const [apiField, message] of Object.entries(error.fields)) {
          const localField = API_FIELD_MAP[apiField];
          if (localField) mapped[localField] = message;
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

  return (
    <div className="page account-page">
      <PageHeader
        eyebrow="Your profile"
        title="Account settings"
        description="Review the identity behind your session and keep your password fresh."
      />

      <div className="account-grid">
        <Card className="account-card profile-card" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">Account information</p>
              <h2 className="panel-title">Profile</h2>
            </div>
            <span className="icon-tile icon-tile--soft" aria-hidden="true">
              <ShieldCheck size={19} />
            </span>
          </div>

          {loadingProfile ? <ProfileSkeleton /> : null}

          {!loadingProfile && loadError ? (
            <Alert
              variant="error"
              title="Could not load your profile"
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={retryLoad}
                  icon={<RefreshCw size={15} aria-hidden="true" />}
                >
                  Retry
                </Button>
              }
            >
              {loadError}
            </Alert>
          ) : null}

          {!loadingProfile && !loadError && profile ? (
            <>
              <div className="profile-identity">
                <Avatar username={profile.username} size="lg" />
                <div className="profile-identity__copy">
                  <p className="profile-identity__name">{profile.username}</p>
                  <p className="profile-identity__email">{profile.email}</p>
                  <span className="pill pill--role">{roleLabel(profile.role)}</span>
                </div>
              </div>

              <dl className="profile-list">
                <div className="profile-list__row">
                  <dt>Username</dt>
                  <dd>{profile.username}</dd>
                </div>
                <div className="profile-list__row">
                  <dt>Email</dt>
                  <dd>{profile.email}</dd>
                </div>
                <div className="profile-list__row">
                  <dt>Role</dt>
                  <dd>
                    <span className="role-chip">
                      <ShieldCheck size={14} aria-hidden="true" />
                      {roleLabel(profile.role)}
                    </span>
                  </dd>
                </div>
                <div className="profile-list__row">
                  <dt>Member since</dt>
                  <dd>{formatAccountDate(profile.created_at)}</dd>
                </div>
              </dl>
              <p className="profile-source">
                <span className="status-dot" aria-hidden="true" />
                Loaded from <code>GET /api/account/me</code>
              </p>
            </>
          ) : null}
        </Card>

        <Card className="account-card security-card" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">Security</p>
              <h2 className="panel-title">Change password</h2>
            </div>
            <span className="icon-tile icon-tile--accent" aria-hidden="true">
              <KeyRound size={19} />
            </span>
          </div>

          <Alert variant="info" className="security-note">
            Changing your password signs out <strong>every</strong> session, including this one. You will sign
            in again with your new password.
          </Alert>

          {formError ? (
            <Alert variant="error" className="auth-alert">
              {formError}
            </Alert>
          ) : null}

          <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
            <InputField
              label="Current password"
              name="current_password"
              type="password"
              value={form.currentPassword}
              onChange={(value) => updateField('currentPassword', value)}
              error={errors.currentPassword}
              placeholder="Enter your current password"
              autoComplete="current-password"
              revealable
              disabled={submitting}
              required
            />
            <div className="field-with-checklist">
              <InputField
                label="New password"
                name="new_password"
                type="password"
                value={form.newPassword}
                onChange={(value) => updateField('newPassword', value)}
                error={errors.newPassword}
                placeholder="At least 12 characters"
                autoComplete="new-password"
                revealable
                disabled={submitting}
                required
              />
              <PasswordChecklist value={form.newPassword} />
            </div>
            <InputField
              label="Confirm new password"
              name="confirm_new_password"
              type="password"
              value={form.confirmNewPassword}
              onChange={(value) => updateField('confirmNewPassword', value)}
              error={errors.confirmNewPassword}
              placeholder="Repeat your new password"
              autoComplete="new-password"
              revealable
              disabled={submitting}
              required
            />

            {errors.currentPassword || errors.newPassword || errors.confirmNewPassword ? (
              <p className="form-hint form-hint--error">
                <CircleAlert size={15} aria-hidden="true" />
                Check the highlighted fields and try again.
              </p>
            ) : null}

            <div className="form-actions">
              <Button
                type="submit"
                size="lg"
                loading={submitting}
                icon={<KeyRound size={17} aria-hidden="true" />}
              >
                {submitting ? 'Updating password…' : 'Change password'}
              </Button>
              {submitting ? (
                <span className="form-status">
                  <Spinner size={15} /> Signing out other sessions…
                </span>
              ) : null}
            </div>
          </form>
        </Card>
      </div>
    </div>
  );
}
