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
  esc,
  fail,
  values,
  close,
} from './ui.js'
const doctor = state.role === 'doctor'
document.body.className = state.role
const view = doctor ? import('./doctor.js') : import('./patient.js')
const legacy = doctor ? null : import('./legacy-login.js')

function doctorLogin() {
  document.title = '随桥 · 医生登录'
  app.innerHTML = `<main class="login"><section class="login-card">
 <div class="login-splash"><div class="brand">${mark}随桥 CareSpan</div><h1>医生工作台</h1><img class="hospital" src="/campus.svg" alt=""></div>
 <form id="doctor-login"><h2>欢迎登录</h2><p>登录医生工作台</p>
 <label>用户名<input name="user" type="text" placeholder="用户名" required autocomplete="off" value="doctor"></label>
 <label>密码<input name="password" type="password" placeholder="密码" required autocomplete="off" value="demo"></label>
 <button type="submit" class="btn primary wide">登录</button><p class="form-error error" hidden role="alert"></p>
 </form></section></main>`
  $('#doctor-login input').focus()
}
forms[doctor ? 'doctor-login' : 'patient-login'] = async (f) => {
  await post('login', values(f))
  if (legacy) (await legacy).stopTimer()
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
    const screen = await view
    await refresh()
    if (!isCurrent()) return
    const args = route()
    document.title = doctor
      ? '随桥 · 医生端'
      : args[0] === 'care'
        ? '随桥 · 患者端'
        : '患者档案'
    await (doctor ? screen.desktop : screen.mobile)(args, isCurrent)
    if (isCurrent()) window.scrollTo(0, 0)
  } catch (e) {
    if (!isCurrent()) return
    if (e.status === 401) {
      if (doctor) doctorLogin()
      else (await legacy).legacyLogin()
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
