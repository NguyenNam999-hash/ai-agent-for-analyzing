import { render } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { vi } from 'vitest';
import { AppRoutes } from '../App';
import { AuthProvider } from '../auth/AuthProvider';
import { LanguageProvider } from '../i18n';
import { ThemeProvider } from '../theme/ThemeProvider';
import type { FakeBackend } from './fakeBackend';

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location" hidden>{`${location.pathname}${location.search}`}</output>;
}

export function renderApp(backend: FakeBackend, initialEntry = '/') {
  vi.stubGlobal('fetch', vi.fn(backend.handle));
  return render(
    <LanguageProvider>
      <ThemeProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[initialEntry]}>
            <AppRoutes />
            <LocationProbe />
          </MemoryRouter>
        </AuthProvider>
      </ThemeProvider>
    </LanguageProvider>,
  );
}
