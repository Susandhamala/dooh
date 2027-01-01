const $ = id => document.getElementById(id)

// Bend each ad onto the board in its photo: a projective map from a flat rectangle to the board's four corners.
function bend(scene) {
  const face = scene.querySelector('.face')
  const width = 400
  const height = width / Number(scene.dataset.ratio)
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] =
    JSON.parse(scene.dataset.corners).map(([x, y]) => [x * scene.clientWidth, y * scene.clientHeight])
  const [dx1, dy1, dx2, dy2] = [x1 - x2, y1 - y2, x3 - x2, y3 - y2]
  const [sx, sy] = [x0 - x1 + x2 - x3, y0 - y1 + y2 - y3]
  const det = dx1 * dy2 - dx2 * dy1
  if (!det) return
  const g = (sx * dy2 - dx2 * sy) / det
  const h = (dx1 * sy - sx * dy1) / det
  const [a, b, d, e] = [x1 - x0 + g * x1, x3 - x0 + h * x3, y1 - y0 + g * y1, y3 - y0 + h * y3]
  face.style.width = `${width}px`
  face.style.height = `${height}px`
  face.style.transform = `matrix3d(${[a / width, d / width, 0, g / width, b / height, e / height, 0, h / height,
    0, 0, 1, 0, x0, y0, 0, 1].join()})`
  face.style.visibility = 'visible'
}
const resized = new ResizeObserver(entries => { for (const { target } of entries) if (target.clientWidth) bend(target) })
for (const scene of document.querySelectorAll('.scene')) resized.observe(scene)

// Booking: days, picture and price, with the picture on the board while you choose.
const booking = $('booking')
if (booking && $('send')) {
  const { first_day: first, last_day: last, picture } = booking.elements
  const preview = $('preview')
  const face = preview.parentElement
  const days = [...$('days').querySelectorAll('button[data-day]')]
  const full = new Set(days.filter(day => day.classList.contains('full')).map(day => day.dataset.day))
  const long = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
  const money = amount => `NPR ${amount.toLocaleString('en-US')}`

  const show = () => {
    URL.revokeObjectURL(preview.src)
    const file = picture.files[0]
    if (file) preview.src = URL.createObjectURL(file)
    preview.hidden = !file
    face.querySelector('span').hidden = !!file
    $('preview-hint').textContent = file ? 'This is how it will look.' : 'Your picture shows up on the board here.'
  }
  const fit = () => preview.classList.toggle('fill', booking.elements.fit.value === 'fill')
  picture.addEventListener('change', show)
  for (const choice of booking.elements.fit) choice.addEventListener('change', fit)
  fit()

  const update = () => {
    const count = Math.round((new Date(last.value) - new Date(first.value)) / 86400000) + 1
    const known = count > 0
    const inside = day => known && day >= first.value && day <= last.value
    for (const day of days) day.setAttribute('aria-pressed', inside(day.dataset.day))
    const blocked = [...full].find(inside)
    const problem = blocked ? `${long.format(new Date(blocked))} is full. Choose days without it.`
      : count > Number(booking.dataset.most) ? `Book up to ${booking.dataset.most} days at a time.`
      : first.value && last.value && !known ? 'The last day is before the first day.' : ''
    $('bill-problem').textContent = problem
    $('bill-problem').hidden = !problem
    $('send').disabled = !!problem
    $('bill-days').textContent = known ? `${long.format(new Date(first.value))} to ${long.format(new Date(last.value))}` : 'Not chosen yet'
    const price = Number(booking.dataset.price)
    $('bill-rate').textContent = known ? `${money(price)} × ${count} ${count === 1 ? 'day' : 'days'}` : `${money(price)} a day`
    $('bill-total').textContent = known ? money(price * count) : '-'
  }
  // The first press starts a new stretch; the next press on a later day ends it.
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

// Two months at a time.
const months = [...document.querySelectorAll('.month')]
if (months.length) {
  const moves = [...document.querySelectorAll('[data-move]')]
  let at = 0
  for (const move of moves) {
    move.addEventListener('click', () => {
      at += Number(move.dataset.move)
      months.forEach((month, index) => { month.hidden = index < at || index > at + 1 })
      moves[0].disabled = at === 0
      moves[1].disabled = at >= months.length - 2
    })
  }
}

// Maps. Titles are set as text, never as HTML: owners type them.
const element = (tag, text, className = '') => Object.assign(document.createElement(tag), { textContent: text, className })
function street(box, options) {
  const map = L.map(box, { scrollWheelZoom: false, ...options })
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, referrerPolicy: 'origin', attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(map)
  map.on('focus', () => map.scrollWheelZoom.enable()).on('blur', () => map.scrollWheelZoom.disable())
  return map
}
for (const box of document.querySelectorAll('[data-pins]')) {
  const pins = JSON.parse(box.dataset.pins)
  const map = street(box)
  const all = L.latLngBounds(pins.map(pin => [pin.lat, pin.lng]))
  for (const pin of pins) {
    const label = element('span', pin.price, 'pin')
    const marker = L.marker([pin.lat, pin.lng], { icon: L.divIcon({ html: label, className: '', iconSize: [0, 0] }), title: pin.title, riseOnHover: true }).addTo(map)
    const card = element('div', '', 'pin-card')
    const link = element('a', pin.title)
    link.href = pin.url
    card.append(link, element('span', pin.place), element('b', `${pin.price} a day`))
    marker.bindPopup(card, { offset: [0, -28] })
    const board = document.querySelector(`[data-board="${pin.id}"]`)
    const light = on => () => { label.classList.toggle('lit', on); marker.setZIndexOffset(on ? 1000 : 0) }
    for (const [event, on] of [['mouseenter', true], ['focus', true], ['mouseleave', false], ['blur', false]]) {
      board?.addEventListener(event, light(on))
    }
  }
  // Far out, prices would cover each other, so pins shrink to dots.
  map.on('zoomend', () => box.classList.toggle('far', map.getZoom() < 11))
  const everything = () => map.fitBounds(all, { padding: [45, 45], maxZoom: 15 })
  if (pins.length) everything()
  else map.setView([28.2, 84.2], 7)
  box.classList.toggle('far', map.getZoom() < 11)
  for (const button of document.querySelectorAll('[data-view]')) {
    button.addEventListener('click', () => {
      if (button.dataset.view === 'all') return everything()
      const [lat, lng, zoom] = button.dataset.view.split(',').map(Number)
      map.setView([lat, lng], zoom)
    })
  }
}
for (const box of document.querySelectorAll('[data-pick]')) {
  const { lat, lng } = box.closest('form').elements
  const map = street(box).setView([27.7, 85.32], 12)
  let marker
  const mark = point => {
    marker?.remove()
    marker = L.marker(point, { icon: L.divIcon({ html: element('span', 'Here', 'pin lit'), className: '', iconSize: [0, 0] }) }).addTo(map)
  }
  map.on('click', event => {
    lat.value = event.latlng.lat.toFixed(6)
    lng.value = event.latlng.lng.toFixed(6)
    mark(event.latlng)
  })
  if (lat.value && lng.value) { mark([lat.value, lng.value]); map.setView([lat.value, lng.value], 15) }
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

// The ads on the home page take turns, like on a real screen.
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
