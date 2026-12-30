// The page's own words, in the language chosen on this device. The server sends the translations.
let words = {}

// Gives the translation of some English, with its blanks filled in: tr('{n} players', { n: 3 })
export function tr(english, blanks = {}) {
  return (words[english] ?? english).replace(/\{(\w+)\}/g, (blank, name) => blanks[name] ?? blank)
}

// The language someone picked here before, or else the one their phone or browser is set to.
let picked = null
export function language() {
  try { picked = localStorage.getItem('language') ?? picked } catch { /* private browsing: kept in memory */ }
  return picked ?? navigator.language
}

// Everything written in the HTML file, kept in English so it can be translated again later: [how to change it, English]
const written = []
const texts = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT)
while (texts.nextNode()) {
  const node = texts.currentNode
  if (node.data.trim()) written.push([text => { node.data = text }, node.data.trim()])
}
for (const name of ['aria-label', 'placeholder']) {
  for (const node of document.querySelectorAll(`[${name}]`)) written.push([text => node.setAttribute(name, text), node.getAttribute(name)])
}

// Called when the server sends the words, which is before it sends anything to draw.
export function useWords(m) {
  words = m.words
  document.documentElement.lang = m.language
  for (const [change, english] of written) change(tr(english))
  for (const list of document.querySelectorAll('.language')) {
    list.replaceChildren(...Object.entries(m.languages).map(([code, name]) => new Option(name, code)))
    list.value = m.language
  }
}

// Makes the language lists on the page work.
export function languageLists(send) {
  for (const list of document.querySelectorAll('.language')) {
    list.onchange = () => {
      picked = list.value
      try { localStorage.setItem('language', picked) } catch { /* private browsing */ }
      send({ t: 'language', language: picked }) // if it isn't connected, the server is told once it is
    }
  }
}
