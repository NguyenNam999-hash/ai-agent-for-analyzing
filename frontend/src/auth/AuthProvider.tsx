import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { authStore, type AuthStore } from './authStore';

const AuthContext = createContext<AuthStore | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  // Reset in-memory state before the first render of this provider. A lazy state
  // initializer runs once per mount (twice only under StrictMode's purity check).
  useState(() => {
    authStore.prepareInitialization();
    return null;
  });

  useEffect(() => {
    void authStore.startInitialization();
  }, []);

  return <AuthContext.Provider value={authStore}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const store = useContext(AuthContext);
  if (!store) {
    throw new Error('useAuth must be used inside AuthProvider.');
  }
  const state = useSyncExternalStore(store.subscribe, store.getState, store.getState);
  return {
    ...state,
    isAuthenticated: state.status === 'authenticated',
    isInitializing: state.status === 'initializing',
    login: store.login,
    logout: store.logout,
    refreshSession: store.refreshSession,
    clearSession: store.clearSession,
  };
}
