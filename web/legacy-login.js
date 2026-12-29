// 仅由显式启用旧患者端的本机回归服务加载。
import { $, app, actions, icon, post } from './ui.js'

let tick
export function legacyLogin() {
  clearInterval(tick)
  document.title = '本机回归 · 患者档案'
  app.innerHTML = `<main class="gateway auth-gate"><header class="tenant"><span class="tenant-mark">${icon('plus', 30)}</span><span><b>随桥</b><small>患者服务中心</small></span></header>
 <section class="gate-text"><div class="eyebrow">家庭健康档案</div><h1>家庭成员</h1></section>
 <form id="patient-login" class="gate-box"><div class="row between"><h2>登录患者端</h2><span class="secure">${icon('lock', 13)}安全登录</span></div>

 <label for="mobile">手机号</label><div class="gate-field">${icon('phone')}<input name="mobile" id="mobile" placeholder="请输入手机号" type="tel" inputmode="numeric" maxlength="11" required pattern="1[3-9][0-9]{9}" autocomplete="off"></div>
 <label for="code">短信验证码</label><div class="gate-field">${icon('chat')}<input id="code" name="code" placeholder="请输入 6 位验证码" autocomplete="off" inputmode="numeric" maxlength="6" required><button class="plain" id="get-code" type="button" data-act="code">获取验证码</button></div>
 <div id="code-hint"></div><button class="btn primary wide">进入患者端 ${icon('arrow')}</button>
 <p class="form-error error" hidden role="alert"></p>
 </form><div class="local-login"><button type="button" class="plain" data-act="test-number">使用测试号</button></div></main>`
  $('#mobile').focus({ preventScroll: true })
}

export function stopTimer() {
  clearInterval(tick)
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
  $('#code-hint').textContent = '验证码 ' + r.code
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
