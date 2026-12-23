import {
  $,
  app,
  actions,
  forms,
  state,
  route,
  refresh,
  post,
  mark,
  icon,
  esc,
  fail,
  values,
  close,
} from './ui.js'
import { desktop } from './doctor.js'
import { mobile } from './patient.js'
const doctor = state.role === 'doctor'
document.body.className = state.role
let tick
function login() {
  clearInterval(tick)
  document.title = doctor ? '医生工作台 · 登录（本地）' : '默认租户 · 患者档案（本地）'
  app.innerHTML = doctor
    ? `<main class="login"><section class="login-card">
 <div class="login-splash"><div class="brand">${mark}疾病管理</div><h1>医生工作台</h1><p>管理随访方案，持续跟进患者健康。</p><img class="hospital" src="/campus.svg" alt=""></div>
 <form id="doctor-login"><h2>欢迎登录</h2><p>请使用医院分配的账号登录</p>
 <label>用户名<input name="user" type="text" placeholder="用户名" required autocomplete="off" value="doctor"></label>
 <label>密码<input name="password" type="password" placeholder="密码" required autocomplete="off" value="demo"></label>
 <button type="submit" class="btn primary wide">登录</button><p class="form-error error" hidden role="alert"></p>
 <span class="demo-note">本机复刻 · 已填演示账号，请勿输入真实账号</span></form></section></main>`
    : `<main class="gateway auth-gate"><header class="tenant"><span class="tenant-mark">${icon('plus', 30)}</span><span><b>默认租户</b><small>患者服务中心</small></span></header>
 <section class="gate-text"><div class="eyebrow">家庭健康档案</div><h1>把家人的档案<br>放在手边</h1><p>登录后可以为家庭成员建立独立档案，用唯一的院内 MRN 管理每位患者。</p></section>
 <form id="patient-login" class="gate-box"><div class="row between"><h2>登录患者端</h2><span class="secure">${icon('lock', 13)}安全登录</span></div>
 <p>使用手机号与短信验证码登录</p>
 <label for="mobile">手机号</label><div class="gate-field">${icon('phone')}<input name="mobile" id="mobile" placeholder="请输入手机号" type="tel" inputmode="numeric" maxlength="11" required pattern="1[3-9][0-9]{9}" autocomplete="off"></div>
 <label for="code">短信验证码</label><div class="gate-field">${icon('chat')}<input id="code" name="code" placeholder="请输入 6 位验证码" autocomplete="off" inputmode="numeric" maxlength="6" required><button class="plain" id="get-code" type="button" data-act="code">获取验证码</button></div>
 <div id="code-hint"></div><button class="btn primary wide">进入患者端 ${icon('arrow')}</button>
 <p class="form-error error" hidden role="alert"></p><small>验证码 1 分钟内有效；未注册的手机号首次登录会自动建账户。</small>
 </form><div class="local-login">仅本机模拟短信，<button type="button" class="plain" data-act="test-number">使用虚构测试号</button></div></main>`
  if (doctor) $('#doctor-login input').focus()
  else $('#mobile').focus({ preventScroll: true })
}
actions['test-number'] = async () => {
  $('#mobile').value = '13000000001'
  await issue()
}
async function issue() {
  const b = $('#get-code'),
    input = $('#mobile')
  if (!input.reportValidity()) return
  const value = input.value
  const r = await post('code', { mobile: value })
  if (input.value !== value) return
  $('#code-hint').textContent = '本地测试验证码 ' + r.code + '，已自动填入'
  $('#code').value = r.code
  $('.form-error').hidden = true
  clearInterval(tick)
  const expires = Date.now() + 60000
  const update = () => {
    const t = Math.ceil((expires - Date.now()) / 1000)
    if (t <= 0 || input.value !== value) {
      clearInterval(tick)
      b.disabled = false
      b.textContent = '获取验证码'
      $('#code-hint').textContent = ''
      $('#code').value = ''
      return
    }
    b.textContent = t + ' 秒后获取'
    b.disabled = true
  }
  update()
  tick = setInterval(update, 500)
}
actions.code = issue
forms['patient-login'] = forms['doctor-login'] = async (f) => {
  await post('login', values(f))
  clearInterval(tick)
  await render()
}
actions.logout = async () => {
  await post('logout')
  history.replaceState(null, '', location.pathname)
  location.reload()
}
async function render() {
  const gen = ++state.generation
  const isCurrent = () => gen === state.generation
  close()
  $('#layer').replaceChildren()
  try {
    await refresh()
    if (!isCurrent()) return
    const args = route()
    document.title = doctor
      ? '疾病管理 · 医生端（本地）'
      : args[0] === 'care'
        ? '疾病管理 · 患者端（本地）'
        : '默认租户 · 患者档案（本地）'
    await (doctor ? desktop : mobile)(args, isCurrent)
    if (isCurrent()) window.scrollTo(0, 0)
  } catch (e) {
    if (!isCurrent()) return
    if (e.status === 401) {
      login()
      return
    }
    app.innerHTML = `<main class="center-error"><h1>暂时无法打开此页</h1><p>${esc(e.message)}</p><div class="row"><button class="btn primary" data-act="retry">重试</button><a href="#" class="btn">返回首页</a></div></main>`
    if (!e.status) console.error(e)
  } finally {
    if (isCurrent()) app.removeAttribute('aria-busy')
  }
}
state.render = render
actions.retry = render
window.addEventListener('hashchange', render)
window.addEventListener('unhandledrejection', (ev) => fail(ev.reason))
render()
