'use strict';
// Sign-in and learner registration. The server sets an HttpOnly session cookie;
// nothing about identity or progress is kept in browser storage.
(() => {
  const $ = id => document.getElementById(id);
  const message = $('auth-message');

  function show(mode) {
    const register = mode === 'register';
    $('login-form').hidden = register;
    $('register-form').hidden = !register;
    $('show-login').setAttribute('aria-pressed', String(!register));
    $('show-register').setAttribute('aria-pressed', String(register));
    message.hidden = true;
  }

  function safeNext(fallback) {
    const next = new URLSearchParams(location.search).get('next');
    // Only same-site paths; never a protocol-relative or absolute URL.
    return next && /^\/(?!\/)[\w\-./]*$/.test(next) ? next : fallback;
  }

  async function submit(form, url) {
    const button = form.querySelector('button[type=submit]');
    const body = Object.fromEntries(new FormData(form));
    if (body.username) body.username = body.username.trim().toLowerCase();
    button.disabled = true;
    message.hidden = true;
    try {
      const response = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body), credentials: 'same-origin'});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = Array.isArray(data.detail) ? 'Check each field and try again.' : data.detail;
        throw Error(detail || 'Sign-in is unavailable right now. Try again.');
      }
      location.assign(data.unlocked ? safeNext('/') : '/onboarding');
    } catch (error) {
      message.textContent = error.message;
      message.hidden = false;
      button.disabled = false;
    }
  }

  $('show-login').onclick = () => show('login');
  $('show-register').onclick = () => show('register');
  $('login-form').onsubmit = event => { event.preventDefault(); submit(event.target, '/api/auth/login'); };
  $('register-form').onsubmit = event => { event.preventDefault(); submit(event.target, '/api/auth/register'); };
  fetch('/api/auth/session', {cache: 'no-store'}).then(r => r.json()).then(data => {
    if (!data.registration_open) {
      $('show-register').disabled = true;
      $('show-register').title = 'New learner sign-up is not configured on this server.';
    }
  }).catch(() => {});
})();
