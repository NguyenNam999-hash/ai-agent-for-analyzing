interface LogoProps {
  tone?: 'on-dark' | 'on-light';
  compact?: boolean;
  showTagline?: boolean;
  className?: string;
}

export function Logo({ tone = 'on-light', compact = false, showTagline = true, className = '' }: LogoProps) {
  return (
    <span className={`brand brand--${tone} ${compact ? 'brand--compact' : ''} ${className}`.trim()}>
      <span className="brand__mark" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
      </span>
      {!compact ? (
        <span className="brand__text">
          <span className="brand__name">Lattice</span>
          {showTagline ? <span className="brand__tagline">Operations workspace</span> : null}
        </span>
      ) : null}
    </span>
  );
}
