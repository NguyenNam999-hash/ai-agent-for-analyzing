import { Check } from 'lucide-react';
import { passwordRequirements } from '../../utils/validation';

export function PasswordChecklist({ value }: { value: string }) {
  const requirements = passwordRequirements(value);
  return (
    <ul className="password-checklist" aria-label="Password requirements">
      {requirements.map((requirement) => (
        <li
          key={requirement.label}
          className={`password-checklist__item ${requirement.met ? 'is-met' : ''}`}
        >
          <span className="password-checklist__mark" aria-hidden="true">
            {requirement.met ? <Check size={12} strokeWidth={3} /> : null}
          </span>
          <span>{requirement.label}</span>
          <span className="sr-only">{requirement.met ? ' — met' : ' — not met yet'}</span>
        </li>
      ))}
    </ul>
  );
}
