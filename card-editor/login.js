'use strict';

const form = document.querySelector('#admin-login');
const notice = document.querySelector('#login-status');
const button = form.querySelector('button');
async function login() {
  if (button.disabled || !form.reportValidity()) return;
  button.disabled = true;
  notice.textContent = '로그인 확인 중입니다.';
  try {
    const result = await fetch(form.action, {
      method: 'POST',
      headers: {Accept: 'application/json'},
      body: new URLSearchParams(new FormData(form))
    });
    if (result.status === 401) throw Error('비밀번호를 확인해 주세요.');
    if (!result.ok) throw Error(`로그인 요청이 실패했습니다. (HTTP ${result.status})`);
    const session = await fetch('/admin/deck', {cache:'no-store'});
    if (session.status === 401) throw Error('미리보기에서 로그인 세션을 저장하지 못했습니다. 미리보기를 새 탭에서 열어 주세요.');
    if (!session.ok) throw Error(`편집기 연결에 실패했습니다. (HTTP ${session.status})`);
    location.replace('/admin');
  } catch (error) {
    notice.textContent = error.message;
    button.disabled = false;
  }
}
button.addEventListener('click', event => { event.preventDefault(); void login(); });
form.addEventListener('submit', event => { event.preventDefault(); void login(); });
