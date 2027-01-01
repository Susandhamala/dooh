const $ = id => document.getElementById(id)

// Booking: show the picture on the board, the price, and the chosen days in the calendar.
const booking = $('booking')
if (booking) {
  const preview = $('preview')
  const { first_day: first, last_day: last, picture } = booking.elements
  picture.addEventListener('change', () => {
    URL.revokeObjectURL(preview.src)
    const file = picture.files[0]
    if (file) preview.src = URL.createObjectURL(file)
    preview.hidden = !file
    $('preview-text').hidden = !!file
  })
  const days = [...$('days').querySelectorAll('button')]
  const update = () => {
    const count = Math.round((new Date(last.value) - new Date(first.value)) / 86400000) + 1
    const known = count > 0
    $('total').textContent = `NPR ${(Number(booking.dataset.price) * (known ? count : 1)).toLocaleString('en-US')}`
    $('total-days').textContent = known ? `for ${count} ${count === 1 ? 'day' : 'days'}` : 'a day'
    for (const day of days) {
      day.setAttribute('aria-pressed', known && day.dataset.day >= first.value && day.dataset.day <= last.value)
    }
  }
  // First press starts a new stretch, the next press on a later day ends it.
  let open = false
  $('days').addEventListener('click', event => {
    const day = event.target.closest('button')?.dataset.day
    if (!day) return
    if (!open || day < first.value) { first.value = day; open = true } else open = false
    last.value = day
    update()
  })
  first.addEventListener('change', update)
  last.addEventListener('change', update)
  update()
}

// Sign in with one press on a demo account.
const login = $('login')
for (const account of document.querySelectorAll('[data-account]')) {
  account.addEventListener('click', () => {
    login.elements.username.value = login.elements.password.value = account.dataset.account
    login.requestSubmit()
  })
}

for (const form of document.querySelectorAll('[data-ask]')) askFirst(form)
function askFirst(form) {
  form.addEventListener('submit', event => { if (!confirm(form.dataset.ask)) event.preventDefault() })
}

for (const box of document.querySelectorAll('.copy')) {
  const button = box.querySelector('button')
  button.addEventListener('click', async () => {
    const pre = box.querySelector('pre')
    let copied
    if (navigator.clipboard) copied = await navigator.clipboard.writeText(pre.textContent).then(() => true, () => false)
    if (!copied) { // browsers hide the clipboard from plain http pages on the network
      getSelection().selectAllChildren(pre)
      copied = document.execCommand('copy')
    }
    button.textContent = copied ? 'Copied' : 'Press Ctrl+C'
    setTimeout(() => { button.textContent = 'Copy' }, 2000)
  })
}

$('lab-form')?.addEventListener('submit', event => {
  const button = event.target.querySelector('button')
  button.disabled = true
  button.textContent = 'Attacking…'
})

// The board on the home page takes turns, like a real one.
const turns = document.querySelector('[data-turns]')
if (turns && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const pictures = [...turns.children]
  let at = 0
  setInterval(() => {
    pictures[at].hidden = true
    at = (at + 1) % pictures.length
    pictures[at].hidden = false
  }, 5000)
}

// Tell the owner the moment the new screen connects.
const pairing = $('pairing')
if (pairing) {
  const ask = async () => (await (await fetch(pairing.dataset.url)).json()).device
  let before
  const timer = setInterval(async () => {
    try {
      const device = await ask()
      if (before === undefined) before = device
      if (!device || device === before) return
      clearInterval(timer)
      pairing.textContent = 'Connected. This screen now belongs to the board and gets its ads.'
      pairing.className = 'notice good'
    } catch { /* the portal is restarting; the next try tells */ }
  }, 2000)
}

// Screens and ads refresh themselves, unless someone is using that part of the page.
const live = document.querySelector('[data-live]')
if (live) {
  setInterval(async () => {
    if (document.hidden || live.contains(document.activeElement)) return
    try {
      const answer = await fetch(location.href)
      const fresh = new DOMParser().parseFromString(await answer.text(), 'text/html').querySelector('[data-live]')
      if (!answer.ok || !fresh || live.contains(document.activeElement)) return
      live.replaceChildren(...fresh.childNodes)
      for (const form of live.querySelectorAll('[data-ask]')) askFirst(form)
    } catch { /* offline: keep what is shown */ }
  }, 10000)
}
