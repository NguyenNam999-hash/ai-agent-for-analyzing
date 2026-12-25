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

export function validatePassword(value: string): string {
  if (!value) return 'Password is required.';
  if (value.length < PASSWORD_MIN_LENGTH) return `Use at least ${PASSWORD_MIN_LENGTH} characters.`;
  if (value.length > 128) return 'Use 128 characters or fewer.';
  if (!/[A-Z]/.test(value)) return 'Add at least one uppercase letter.';
  if (!/[a-z]/.test(value)) return 'Add at least one lowercase letter.';
  if (!/\d/.test(value)) return 'Add at least one number.';
  if (!/[^A-Za-z0-9\s]/.test(value)) return 'Add at least one symbol.';
  return '';
}

export function validateRequired(value: string, label: string): string {
  return value ? '' : `${label} is required.`;
}

export interface PasswordRequirement {
  label: string;
  met: boolean;
}

export function passwordRequirements(value: string): PasswordRequirement[] {
  return [
    { label: '12+ characters', met: value.length >= PASSWORD_MIN_LENGTH },
    { label: 'Uppercase letter', met: /[A-Z]/.test(value) },
    { label: 'Lowercase letter', met: /[a-z]/.test(value) },
    { label: 'Number', met: /\d/.test(value) },
    { label: 'Symbol', met: /[^A-Za-z0-9\s]/.test(value) },
  ];
}

export function allRequirementsMet(value: string): boolean {
  return passwordRequirements(value).every((requirement) => requirement.met);
}
