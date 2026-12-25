import { LoaderCircle } from 'lucide-react';

export function Spinner({ size = 20, label }: { size?: number; label?: string }) {
  return (
    <span className="spinner" role={label ? 'status' : undefined} aria-label={label}>
      <LoaderCircle size={size} className="spinner__icon" aria-hidden="true" />
    </span>
  );
}
