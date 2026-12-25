import { CircleAlert, CircleCheck, Info } from 'lucide-react';
import type { ReactNode } from 'react';

type AlertVariant = 'error' | 'success' | 'info' | 'warning';

interface AlertProps {
  variant?: AlertVariant;
  title?: string;
  children: ReactNode;
  action?: ReactNode;
  className?: string;
}

const ICONS = {
  error: CircleAlert,
  success: CircleCheck,
  info: Info,
  warning: CircleAlert,
} as const;

export function Alert({ variant = 'info', title, children, action, className = '' }: AlertProps) {
  const Icon = ICONS[variant];
  const role = variant === 'error' || variant === 'warning' ? 'alert' : 'status';
  return (
    <div className={`alert alert--${variant} ${className}`.trim()} role={role}>
      <Icon size={18} className="alert__icon" aria-hidden="true" />
      <div className="alert__body">
        {title ? <p className="alert__title">{title}</p> : null}
        <div className="alert__text">{children}</div>
      </div>
      {action ? <div className="alert__action">{action}</div> : null}
    </div>
  );
}
