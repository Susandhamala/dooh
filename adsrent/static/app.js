// Booking form: show the chosen picture on the board and the total for the chosen days.
const booking = document.getElementById('booking')
if (booking) {
  const preview = document.getElementById('preview')
  booking.picture.addEventListener('change', () => {
    URL.revokeObjectURL(preview.src)
    const file = booking.picture.files[0]
    if (file) preview.src = URL.createObjectURL(file)
    preview.hidden = !file
    document.getElementById('preview-text').hidden = !!file
  })
  const total = () => {
    const days = Math.round((new Date(booking.last_day.value) - new Date(booking.first_day.value)) / 86400000) + 1
    const known = days > 0
    const amount = Number(booking.dataset.price) * (known ? days : 1)
    document.getElementById('total').textContent = `NPR ${amount.toLocaleString('en-US')}`
    document.getElementById('total-days').textContent = known ? `for ${days} ${days === 1 ? 'day' : 'days'}` : 'a day'
  }
  booking.first_day.addEventListener('change', total)
  booking.last_day.addEventListener('change', total)
  total()
}

document.getElementById('lab-form')?.addEventListener('submit', event => {
  const button = event.target.querySelector('button')
  button.disabled = true
  button.textContent = 'Running…'
})
