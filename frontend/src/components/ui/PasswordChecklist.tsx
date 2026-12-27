import { Check } from 'lucide-react';
import { useI18n } from '../../i18n';
import { passwordRequirements } from '../../utils/validation';

export function PasswordChecklist({ value }: { value: string }) {
  const { t } = useI18n();
  const requirements = passwordRequirements(value);
  return (
    <ul className="password-checklist" aria-label={t('passwordChecklist.aria')}>
      {requirements.map((requirement) => (
        <li
          key={requirement.key}
          className={`password-checklist__item ${requirement.met ? 'is-met' : ''}`}
        >
          <span className="password-checklist__mark" aria-hidden="true">
            {requirement.met ? <Check size={12} strokeWidth={3} /> : null}
          </span>
          <span>{t(requirement.key)}</span>
          <span className="sr-only">
            {requirement.met ? t('passwordChecklist.met') : t('passwordChecklist.notMet')}
          </span>
        </li>
      ))}
    </ul>
  );
}
