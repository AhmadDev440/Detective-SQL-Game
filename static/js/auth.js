// auth.js — shared logic for the login and signup forms.

function initAuthForm(formId, endpoint, submitBtnId, errorMsgId) {
  const form = document.getElementById(formId);
  const submitBtn = document.getElementById(submitBtnId);
  const errorMsg = document.getElementById(errorMsgId);

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    errorMsg.classList.remove('show');
    errorMsg.textContent = '';

    const email = document.getElementById('email').value.trim();
    const password = document.getElementById('password').value;

    submitBtn.disabled = true;
    const originalText = submitBtn.textContent;
    submitBtn.innerHTML = '<span class="spinner"></span>Working…';

    try {
      const resp = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      });
      const data = await resp.json();

      if (!resp.ok) {
        throw new Error(data.error || 'Something went wrong.');
      }

      window.location.href = '/dashboard';
    } catch (err) {
      errorMsg.textContent = err.message;
      errorMsg.classList.add('show');
      submitBtn.disabled = false;
      submitBtn.textContent = originalText;
    }
  });
}
