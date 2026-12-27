import { CircleAlert, KeyRound, RefreshCw, ShieldCheck } from 'lucide-react';
import { useEffect, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { accountApi } from '../api/client';
import { ApiError } from '../api/http';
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
import { useI18n, type TranslationKey } from '../i18n';
import { formatAccountDate, roleLabel } from '../utils/user';
import { validatePassword, validateRequired, type Translate } from '../utils/validation';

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

const ROLE_KEYS: Record<string, TranslationKey> = {
  admin: 'role.admin',
  manager: 'role.manager',
};

function validatePasswordForm(form: PasswordForm, t: Translate): PasswordErrors {
  const confirmError = !form.confirmNewPassword
    ? t('account.form.confirmPassword.required')
    : form.confirmNewPassword !== form.newPassword
      ? t('account.form.confirmPassword.mismatch')
      : '';
  const reuseError =
    form.currentPassword && form.newPassword && form.currentPassword === form.newPassword
      ? t('account.form.newPassword.reuse')
      : '';
  return {
    currentPassword: validateRequired(
      form.currentPassword,
      t('account.form.currentPassword.label'),
      t,
    ),
    newPassword: validatePassword(form.newPassword, t) || reuseError,
    confirmNewPassword: confirmError,
  };
}

function ProfileSkeleton() {
  const { t } = useI18n();
  return (
    <div className="profile-skeleton" role="status" aria-label={t('account.profile.loadingAria')}>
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
  const { language, t } = useI18n();

  const [profile, setProfile] = useState<Account | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [form, setForm] = useState<PasswordForm>(EMPTY_FORM);
  const [errors, setErrors] = useState<PasswordErrors>({});
  const [formError, setFormError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const retryLoad = () => {
    setLoadingProfile(true);
    setLoadError(null);
    setReloadKey((key) => key + 1);
  };

  const roleText = (role: string) => {
    const key = ROLE_KEYS[role];
    return key ? t(key) : roleLabel(role);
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
        setLoadError(error instanceof ApiError ? error.message : '');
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
    const nextErrors = validatePasswordForm(form, t);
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
        if (error.code === 'INVALID_CURRENT_PASSWORD') {
          mapped.currentPassword = t('account.form.currentPassword.incorrect');
        }
        if (Object.keys(mapped).length > 0) {
          setErrors((current) => ({ ...current, ...mapped }));
        } else {
          setFormError(error.message);
        }
      } else {
        setFormError(t('account.error.network'));
      }
      setSubmitting(false);
    }
  };

  return (
    <div className="page account-page">
      <PageHeader
        eyebrow={t('account.page.eyebrow')}
        title={t('menu.account')}
        description={t('account.page.description')}
      />

      <div className="account-grid">
        <Card className="account-card profile-card" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">{t('account.profile.eyebrow')}</p>
              <h2 className="panel-title">{t('account.profile.title')}</h2>
            </div>
            <span className="icon-tile icon-tile--soft" aria-hidden="true">
              <ShieldCheck size={19} />
            </span>
          </div>

          {loadingProfile ? <ProfileSkeleton /> : null}

          {!loadingProfile && loadError !== null ? (
            <Alert
              variant="error"
              title={t('account.profile.loadErrorTitle')}
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={retryLoad}
                  icon={<RefreshCw size={15} aria-hidden="true" />}
                >
                  {t('account.profile.retry')}
                </Button>
              }
            >
              {loadError || t('account.error.network')}
            </Alert>
          ) : null}

          {!loadingProfile && loadError === null && profile ? (
            <>
              <div className="profile-identity">
                <Avatar username={profile.username} size="lg" />
                <div className="profile-identity__copy">
                  <p className="profile-identity__name">{profile.username}</p>
                  <p className="profile-identity__email">{profile.email}</p>
                  <span className="pill pill--role">{roleText(profile.role)}</span>
                </div>
              </div>

              <dl className="profile-list">
                <div className="profile-list__row">
                  <dt>{t('account.profile.username')}</dt>
                  <dd>{profile.username}</dd>
                </div>
                <div className="profile-list__row">
                  <dt>{t('account.profile.email')}</dt>
                  <dd>{profile.email}</dd>
                </div>
                <div className="profile-list__row">
                  <dt>{t('account.profile.role')}</dt>
                  <dd>
                    <span className="role-chip">
                      <ShieldCheck size={14} aria-hidden="true" />
                      {roleText(profile.role)}
                    </span>
                  </dd>
                </div>
                <div className="profile-list__row">
                  <dt>{t('account.profile.memberSince')}</dt>
                  <dd>
                    {formatAccountDate(profile.created_at, language === 'vn' ? 'vi-VN' : 'en-US')}
                  </dd>
                </div>
              </dl>
              <p className="profile-source">
                <span className="status-dot" aria-hidden="true" />
                {t('account.profile.source')} <code>GET /api/account/me</code>
              </p>
            </>
          ) : null}
        </Card>

        <Card className="account-card security-card" padding="lg">
          <div className="panel-heading">
            <div>
              <p className="eyebrow">{t('account.security.eyebrow')}</p>
              <h2 className="panel-title">{t('account.security.changePassword')}</h2>
            </div>
            <span className="icon-tile icon-tile--accent" aria-hidden="true">
              <KeyRound size={19} />
            </span>
          </div>

          <Alert variant="info" className="security-note">
            {t('account.security.note')}
          </Alert>

          {formError ? (
            <Alert variant="error" className="auth-alert">
              {formError}
            </Alert>
          ) : null}

          <form className="form-stack" onSubmit={(event) => void handleSubmit(event)} noValidate>
            <InputField
              label={t('account.form.currentPassword.label')}
              name="current_password"
              type="password"
              value={form.currentPassword}
              onChange={(value) => updateField('currentPassword', value)}
              error={errors.currentPassword}
              placeholder={t('account.form.currentPassword.placeholder')}
              autoComplete="current-password"
              revealable
              disabled={submitting}
              required
            />
            <div className="field-with-checklist">
              <InputField
                label={t('account.form.newPassword.label')}
                name="new_password"
                type="password"
                value={form.newPassword}
                onChange={(value) => updateField('newPassword', value)}
                error={errors.newPassword}
                placeholder={t('account.form.newPassword.placeholder')}
                autoComplete="new-password"
                revealable
                disabled={submitting}
                required
              />
              <PasswordChecklist value={form.newPassword} />
            </div>
            <InputField
              label={t('account.form.confirmPassword.label')}
              name="confirm_new_password"
              type="password"
              value={form.confirmNewPassword}
              onChange={(value) => updateField('confirmNewPassword', value)}
              error={errors.confirmNewPassword}
              placeholder={t('account.form.confirmPassword.placeholder')}
              autoComplete="new-password"
              revealable
              disabled={submitting}
              required
            />

            {errors.currentPassword || errors.newPassword || errors.confirmNewPassword ? (
              <p className="form-hint form-hint--error">
                <CircleAlert size={15} aria-hidden="true" />
                {t('account.security.fieldsHint')}
              </p>
            ) : null}

            <div className="form-actions">
              <Button
                type="submit"
                size="lg"
                loading={submitting}
                icon={<KeyRound size={17} aria-hidden="true" />}
              >
                {submitting
                  ? t('account.security.updating')
                  : t('account.security.changePassword')}
              </Button>
              {submitting ? (
                <span className="form-status">
                  <Spinner size={15} /> {t('account.security.signingOut')}
                </span>
              ) : null}
            </div>
          </form>
        </Card>
      </div>
    </div>
  );
}
