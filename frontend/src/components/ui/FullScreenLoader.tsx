import { Logo } from './Logo';
import { Spinner } from './Spinner';

export function FullScreenLoader({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="fullscreen-loader" role="status" aria-live="polite">
      <div className="fullscreen-loader__panel">
        <Logo showTagline={false} />
        <div className="fullscreen-loader__status">
          <Spinner size={18} />
          <span>{label}…</span>
        </div>
      </div>
    </div>
  );
}
