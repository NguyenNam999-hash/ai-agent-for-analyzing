import { Eye, EyeOff } from 'lucide-react';
import { useId, useState } from 'react';
import { useI18n } from '../../i18n';

interface InputFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
  id?: string;
  name?: string;
  type?: 'text' | 'email' | 'password';
  error?: string;
  hint?: string;
  placeholder?: string;
  autoComplete?: string;
  autoFocus?: boolean;
  required?: boolean;
  disabled?: boolean;
  revealable?: boolean;
  inputMode?: 'text' | 'email';
  spellCheck?: boolean;
}

export function InputField({
  label,
  value,
  onChange,
  onBlur,
  id,
  name,
  type = 'text',
  error,
  hint,
  placeholder,
  autoComplete,
  autoFocus = false,
  required = false,
  disabled = false,
  revealable = false,
  inputMode,
  spellCheck = false,
}: InputFieldProps) {
  const { t } = useI18n();
  const generatedId = useId();
  const fieldId = id ?? generatedId;
  const errorId = `${fieldId}-error`;
  const hintId = `${fieldId}-hint`;
  const [revealed, setRevealed] = useState(false);
  const isPassword = type === 'password';
  const inputType = isPassword && revealed ? 'text' : type;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(' ') || undefined;

  return (
    <div className={`field ${error ? 'field--invalid' : ''}`}>
      <label className="field__label" htmlFor={fieldId}>
        {label}
        {required ? <span className="field__required" aria-hidden="true"> *</span> : null}
      </label>
      <div className="field__control">
        <input
          id={fieldId}
          name={name}
          aria-label={label}
          className="field__input"
          type={inputType}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onBlur={onBlur}
          placeholder={placeholder}
          autoComplete={autoComplete}
          autoFocus={autoFocus}
          required={required}
          disabled={disabled}
          inputMode={inputMode}
          spellCheck={spellCheck}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
        />
        {isPassword && revealable ? (
          <button
            type="button"
            className="field__reveal"
            onClick={() => setRevealed((current) => !current)}
            aria-label={
              revealed
                ? t('form.hideField', { label: label.toLowerCase() })
                : t('form.showField', { label: label.toLowerCase() })
            }
            aria-pressed={revealed}
            disabled={disabled}
          >
            {revealed ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
          </button>
        ) : null}
      </div>
      {hint && !error ? (
        <p id={hintId} className="field__hint">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="field__error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
