import type { HTMLAttributes, ReactNode } from 'react';

interface CardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  padding?: 'none' | 'sm' | 'md' | 'lg';
}

export function Card({ children, className = '', padding = 'md', ...rest }: CardProps) {
  return (
    <div className={`card card--pad-${padding} ${className}`.trim()} {...rest}>
      {children}
    </div>
  );
}
