// Both classic scripts are deferred in document order. The launch screen is
// already in the DOM even when the larger React module is still downloading.
(() => {
  const screen = document.getElementById('launch-screen')
  if (!screen) return
  screen.querySelector('.launch-retry').addEventListener('click', event => {
    event.preventDefault()
    window.location.reload()
  })
  const app = window.Telegram?.WebApp
  if (!app) return
  app.ready()
  app.expand()
  screen.setAttribute('data-ready', '')
})()
