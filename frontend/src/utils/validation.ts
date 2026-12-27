import type { TranslationKey } from '../i18n';

export type Translate = (
  key: TranslationKey,
  params?: Record<string, string | number>,
) => string;

export const PASSWORD_MIN_LENGTH = 12;
export const USERNAME_HELP =
  '3–32 characters. Lowercase letters, numbers, or underscores, starting with a letter.';

const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const USERNAME_PATTERN = /^[a-z][a-z0-9_]{2,31}$/;

export function validateEmail(value: string): string {
  const email = value.trim();
  if (!email) return 'Email is required.';
  if (!EMAIL_PATTERN.test(email)) return 'Enter a valid email address, like name@example.com.';
  return '';
}

export function validateUsername(value: string): string {
  const username = value.trim();
  if (!username) return 'Username is required.';
  if (username !== username.toLowerCase()) return 'Use lowercase letters only.';
  if (!USERNAME_PATTERN.test(username)) return USERNAME_HELP;
  return '';
}

export function validatePassword(value: string, t?: Translate): string {
  if (!value) {
    return t ? t('validation.password.required') : 'Password is required.';
  }
  if (value.length < PASSWORD_MIN_LENGTH) {
    return t
      ? t('validation.password.minLength', { min: PASSWORD_MIN_LENGTH })
      : `Use at least ${PASSWORD_MIN_LENGTH} characters.`;
  }
  if (value.length > 128) {
    return t ? t('validation.password.maxLength') : 'Use 128 characters or fewer.';
  }
  if (!/[A-Z]/.test(value)) {
    return t ? t('validation.password.uppercase') : 'Add at least one uppercase letter.';
  }
  if (!/[a-z]/.test(value)) {
    return t ? t('validation.password.lowercase') : 'Add at least one lowercase letter.';
  }
  if (!/\d/.test(value)) {
    return t ? t('validation.password.number') : 'Add at least one number.';
  }
  if (!/[^A-Za-z0-9\s]/.test(value)) {
    return t ? t('validation.password.symbol') : 'Add at least one symbol.';
  }
  return '';
}

export function validateRequired(value: string, label: string, t?: Translate): string {
  if (value) return '';
  return t ? t('validation.required', { label }) : `${label} is required.`;
}

export interface PasswordRequirement {
  key: TranslationKey;
  label: string;
  met: boolean;
}

export function passwordRequirements(value: string): PasswordRequirement[] {
  return [
    {
      key: 'passwordChecklist.minLength',
      label: '12+ characters',
      met: value.length >= PASSWORD_MIN_LENGTH,
    },
    {
      key: 'passwordChecklist.uppercase',
      label: 'Uppercase letter',
      met: /[A-Z]/.test(value),
    },
    {
      key: 'passwordChecklist.lowercase',
      label: 'Lowercase letter',
      met: /[a-z]/.test(value),
    },
    { key: 'passwordChecklist.number', label: 'Number', met: /\d/.test(value) },
    {
      key: 'passwordChecklist.symbol',
      label: 'Symbol',
      met: /[^A-Za-z0-9\s]/.test(value),
    },
  ];
}

export function allRequirementsMet(value: string): boolean {
  return passwordRequirements(value).every((requirement) => requirement.met);
}
