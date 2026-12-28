// Sends any error on this page to the server, so it shows up in the terminal running the table.
{
  const report = text => fetch('/page-error', { method: 'POST', body: `${location.pathname}: ${text}` }).catch(() => {})
  addEventListener('error', e => report(`${e.message} (${(e.filename ?? '').split('/').pop()}, line ${e.lineno})`))
  addEventListener('unhandledrejection', e => report(e.reason?.stack ?? e.reason))
}
