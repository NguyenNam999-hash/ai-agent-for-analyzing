import { Navigate, Outlet, useLocation, useSearchParams } from 'react-router-dom';
import { FullScreenLoader } from '../components/ui/FullScreenLoader';
import { safeNextPath } from '../utils/navigation';
import { useAuth } from './AuthProvider';

/** Renders protected pages only after the startup refresh check has finished. */
export function ProtectedRoute() {
  const { status, notice } = useAuth();
  const location = useLocation();

  if (status === 'initializing') {
    return <FullScreenLoader label="Restoring your session" />;
  }
  if (status === 'unauthenticated') {
    const destination = `${location.pathname}${location.search}`;
    const params = new URLSearchParams();
    if (destination && destination !== '/') params.set('next', destination);
    // Preserve intentional sign-out feedback (e.g. password-changed) across the guard redirect.
    if (notice) params.set('notice', notice);
    const query = params.toString();
    return <Navigate to={`/login${query ? `?${query}` : ''}`} replace />;
  }
  return <Outlet />;
}

/** Keeps authenticated users away from login/signup and waits for the startup check. */
export function PublicOnlyRoute() {
  const { status } = useAuth();
  const [searchParams] = useSearchParams();

  if (status === 'initializing') {
    return <FullScreenLoader label="Checking your session" />;
  }
  if (status === 'authenticated') {
    return <Navigate to={safeNextPath(searchParams.get('next')) ?? '/dashboard'} replace />;
  }
  return <Outlet />;
}

export function RootRedirect() {
  const { status } = useAuth();
  if (status === 'initializing') {
    return <FullScreenLoader label="Loading workspace" />;
  }
  return <Navigate to={status === 'authenticated' ? '/dashboard' : '/login'} replace />;
}
