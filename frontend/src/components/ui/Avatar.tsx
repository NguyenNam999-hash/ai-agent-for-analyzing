import { getInitials } from '../../utils/user';

interface AvatarProps {
  username: string;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

export function Avatar({ username, size = 'md', className = '' }: AvatarProps) {
  return (
    <span className={`avatar avatar--${size} ${className}`.trim()} aria-hidden="true">
      {getInitials(username)}
    </span>
  );
}
