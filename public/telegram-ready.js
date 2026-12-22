// The part of Telegram's Mini App interface that this app uses. The official
// script lives on telegram.org. Where that site is blocked, the browser waited
// for it and never started the app, so nothing here comes from other sites.
// Events: https://core.telegram.org/api/web-events
(() => {
  const framed = window.parent !== window
  function send(eventType, eventData = '') {
    if (window.TelegramWebviewProxy) window.TelegramWebviewProxy.postEvent(eventType, JSON.stringify(eventData))
    else if (window.external && 'notify' in window.external) window.external.notify(JSON.stringify({eventType, eventData}))
    else if (framed) window.parent.postMessage(JSON.stringify({eventType, eventData}), '*')
  }

  // Telegram passes the signed launch data after #. It is kept for a reload,
  // because the app removes an opened invitation from the address.
  const hash = location.hash.replace(/^#/, '')
  const params = new URLSearchParams(hash.slice(hash.indexOf('?') + 1))
  let launch = {data: params.get('tgWebAppData') || '', version: params.get('tgWebAppVersion') || ''}
  try {
    if (launch.data) sessionStorage.setItem('telegram-launch', JSON.stringify(launch))
    else launch = JSON.parse(sessionStorage.getItem('telegram-launch')) || launch
  } catch { /* Private mode: a reload will ask to open the app again. */ }
  const [major = 0, minor = 0] = launch.version.split('.').map(Number)
  const modern = major > 6 || (major === 6 && minor > 0)

  // The apps call these functions to report a new theme or size. CSS already follows both.
  const receiveEvent = () => {}
  window.TelegramGameProxy = {receiveEvent}
  window.TelegramGameProxy_receiveEvent = receiveEvent
  window.Telegram = {
    WebView: {receiveEvent},
    WebApp: {
      initData: launch.data,
      ready: () => send('web_app_ready'),
      expand: () => send('web_app_expand'),
      openTelegramLink(url) {
        const link = new URL(url)
        if (framed || modern) send('web_app_open_tg_link', {path_full: link.pathname + link.search})
        else location.href = url
      },
      HapticFeedback: {selectionChanged() { if (modern) send('web_app_trigger_haptic_feedback', {type: 'selection_change'}) }}
    }
  }
  if (framed) {
    window.addEventListener('message', event => {
      if (event.source !== window.parent) return
      let type
      try { type = JSON.parse(event.data).eventType } catch { return }
      if (type !== 'reload_iframe') return
      send('iframe_will_reload')
      location.reload()
    })
    send('iframe_ready', {reload_supported: true})
  }

  // Both scripts are deferred in document order. The launch screen is already
  // in the DOM even when the larger React module is still downloading.
  const screen = document.getElementById('launch-screen')
  if (!screen) return
  const label = document.getElementById('launch-label')
  const waiting = () => screen.isConnected && !screen.inert
  screen.querySelector('.launch-retry').addEventListener('click', event => {
    event.preventDefault()
    window.location.reload()
  })
  setTimeout(() => {
    if (waiting() && !screen.hasAttribute('data-failed'))
      label.textContent = 'Загрузка идёт дольше обычного. Проверь интернет и нажми «Перезагрузить».'
  }, 12000)
  // A learner can send a screenshot of this line, so it names what went wrong.
  window.addEventListener('error', event => {
    const missing = event.target instanceof HTMLScriptElement
    if (!waiting() || !(missing || event.message)) return
    screen.setAttribute('data-failed', '')
    label.textContent = 'Не удалось запустить приложение. '
      + (missing ? 'Файл не загрузился, проверь интернет.' : String(event.message).slice(0, 140))
  }, true)
  window.Telegram.WebApp.ready()
  window.Telegram.WebApp.expand()
  screen.setAttribute('data-ready', '')
})()
