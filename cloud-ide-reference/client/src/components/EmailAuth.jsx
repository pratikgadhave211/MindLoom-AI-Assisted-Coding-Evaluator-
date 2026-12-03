import React, { useState } from 'react';

export default function EmailAuth({ onSignedIn }) {
  const [mode, setMode] = useState('login');
  const [step, setStep] = useState('email');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [otp, setOtp] = useState('');
  const [requestId, setRequestId] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    let path = '/auth/login';
    let body = { email, password };
    if (mode === 'signup' && step === 'email') { path = '/auth/signup/start'; body = { email }; }
    if (mode === 'signup' && step === 'otp') { path = '/auth/signup/verify'; body = { request_id: requestId, otp }; }
    if (mode === 'signup' && step === 'password') { path = '/auth/signup/complete'; body = { password, confirm_password: confirm }; }
    try {
      const response = await fetch('/agent-api' + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || 'Request failed.');
      if (path === '/auth/signup/start') { setRequestId(result.request_id); setStep('otp'); setMessage('Check your email for the code.'); }
      else if (path === '/auth/signup/verify') { setStep('password'); setMessage('Email verified. Choose a password.'); }
      else { setPassword(''); setConfirm(''); onSignedIn(); }
    } catch (error) { setMessage(error.message); }
    finally { setBusy(false); }
  }

  function switchMode() {
    setMode(mode === 'login' ? 'signup' : 'login');
    setStep('email'); setPassword(''); setConfirm(''); setOtp(''); setMessage('');
  }

  return <form onSubmit={submit} className="space-y-3">
    <h2 className="font-semibold">{mode === 'login' ? 'Log in' : 'Create an account'}</h2>
    {(mode === 'login' || step === 'email') && <input type="email" aria-label="Email" placeholder="Email" value={email} onChange={e => setEmail(e.target.value)} required className="w-full p-2 bg-ide-bg border border-ide-border rounded" />}
    {mode === 'signup' && step === 'otp' && <input inputMode="numeric" pattern="[0-9]{6}" aria-label="Verification code" placeholder="6-digit code" value={otp} onChange={e => setOtp(e.target.value)} required className="w-full p-2 bg-ide-bg border border-ide-border rounded" />}
    {(mode === 'login' || step === 'password') && <input type="password" aria-label="Password" placeholder="Password" value={password} onChange={e => setPassword(e.target.value)} required className="w-full p-2 bg-ide-bg border border-ide-border rounded" />}
    {mode === 'signup' && step === 'password' && <input type="password" aria-label="Confirm password" placeholder="Confirm password" value={confirm} onChange={e => setConfirm(e.target.value)} required className="w-full p-2 bg-ide-bg border border-ide-border rounded" />}
    <button disabled={busy} className="px-4 py-2 bg-ide-accent text-ide-bg rounded disabled:opacity-50">{busy ? 'Please wait...' : mode === 'login' ? 'Log in' : step === 'email' ? 'Send code' : step === 'otp' ? 'Verify code' : 'Create account'}</button>
    <button type="button" onClick={switchMode} disabled={busy} className="ml-3 underline">{mode === 'login' ? 'Sign up' : 'Log in instead'}</button>
    {message && <p role="status" className="text-sm text-ide-textMuted">{message}</p>}
  </form>;
}
