import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { authStore } from '../auth/authStore';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

const STRONG = 'StrongPassword123!';

describe('Signup page', () => {
  it('shows field-level validation errors and does not call the API for an empty form', async () => {
    const backend = new FakeBackend();
    const user = userEvent.setup();
    renderApp(backend, '/signup');

    await screen.findByRole('button', { name: 'Create account' });
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText('Email is required.')).toBeInTheDocument();
    expect(screen.getByText('Username is required.')).toBeInTheDocument();
    expect(screen.getByText('Password is required.')).toBeInTheDocument();
    expect(screen.getByText('Please confirm your password.')).toBeInTheDocument();
    expect(screen.getByLabelText(/Email/)).toHaveAttribute('aria-invalid', 'true');
    expect(backend.requestsTo('/api/auth/signup')).toHaveLength(0);
  });

  it('validates email format, username policy, and password confirmation before submitting', async () => {
    const backend = new FakeBackend();
    const user = userEvent.setup();
    renderApp(backend, '/signup');
    await screen.findByRole('button', { name: 'Create account' });

    await user.type(screen.getByLabelText(/Email/), 'not-an-email');
    await user.type(screen.getByLabelText(/Username/), 'bad name!');
    await user.type(screen.getByLabelText('Password'), 'StrongPassword123!');
    await user.type(screen.getByLabelText(/Confirm password/), 'DifferentPassword123!');
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText(/valid email address/i)).toBeInTheDocument();
    expect(screen.getByText(/3–32 characters/i)).toBeInTheDocument();
    expect(screen.getByText('Passwords do not match.')).toBeInTheDocument();
    expect(backend.requestsTo('/api/auth/signup')).toHaveLength(0);
  });

  it('submits valid data, creates a manager account, and redirects to login with a success notice', async () => {
    const backend = new FakeBackend();
    const user = userEvent.setup();
    renderApp(backend, '/signup');
    await screen.findByRole('button', { name: 'Create account' });

    await user.type(screen.getByLabelText(/Email/), 'New.User@Example.com');
    await user.type(screen.getByLabelText(/Username/), 'new_user');
    await user.type(screen.getByLabelText('Password'), STRONG);
    await user.type(screen.getByLabelText(/Confirm password/), STRONG);
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByRole('heading', { name: 'Sign in to Lattice' })).toBeInTheDocument();
    expect(await screen.findByText('Account created')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login');
    expect(screen.getByLabelText(/Email/)).toHaveValue('new.user@example.com');

    const signupCalls = backend.requestsTo('/api/auth/signup', 'POST');
    expect(signupCalls).toHaveLength(1);
    expect(signupCalls[0].body).toMatchObject({
      email: 'new.user@example.com',
      username: 'new_user',
      password: STRONG,
      confirm_password: STRONG,
    });
    expect(JSON.stringify(signupCalls[0].body)).not.toContain('role');
    expect(backend.user('new.user@example.com').role).toBe('manager');

    // Signup alone does not create an authenticated session.
    expect(backend.refreshCookie).toBeNull();
    expect(authStore.getState().accessToken).toBeNull();
    expect(authStore.getState().status).toBe('unauthenticated');
  });

  it('surfaces a duplicate-email API error on the matching field', async () => {
    const backend = new FakeBackend();
    backend.addUser({ email: 'taken@example.com', username: 'existing_user' });
    const user = userEvent.setup();
    renderApp(backend, '/signup');
    await screen.findByRole('button', { name: 'Create account' });

    await user.type(screen.getByLabelText(/Email/), 'taken@example.com');
    await user.type(screen.getByLabelText(/Username/), 'another_user');
    await user.type(screen.getByLabelText('Password'), STRONG);
    await user.type(screen.getByLabelText(/Confirm password/), STRONG);
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText('This email is already registered.')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByLabelText(/Email/)).toHaveAttribute('aria-invalid', 'true');
    });
    expect(screen.getByTestId('location')).toHaveTextContent('/signup');
  });
});
