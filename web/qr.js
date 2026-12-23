function product(a, b) {
  let out = 0
  for (let i = 0; i < 8; i++) {
    if (b & 1) out ^= a
    b >>= 1
    a = (a << 1) ^ (a & 128 ? 0x11d : 0)
  }
  return out
}
function words(bytes) {
  const bits = []
  function put(v, count) {
    for (let i = count - 1; i >= 0; i--) bits.push((v >>> i) & 1)
  }
  put(4, 4)
  put(bytes.length, 8)
  bytes.forEach((b) => put(b, 8))
  put(0, 4)
  const data = []
  for (let i = 0; i < bits.length; i += 8) data.push(bits.slice(i, i + 8).reduce((a, b) => 2 * a + b, 0))
  for (let n = 0; data.length < 80; n++) data.push(n % 2 ? 17 : 236)
  let generator = [1],
    root = 1
  for (let i = 0; i < 20; i++) {
    const next = Array(generator.length + 1).fill(0)
    generator.forEach((v, j) => {
      next[j] ^= v
      next[j + 1] ^= product(v, root)
    })
    generator = next
    root = product(root, 2)
  }
  const rem = data.concat(Array(20).fill(0))
  for (let k = 0; k < data.length; k++) {
    const coef = rem[k]
    generator.forEach((v, i) => {
      rem[k + i] ^= product(v, coef)
    })
  }
  return data.concat(rem.slice(-20))
}
export function qrSvg(text) {
  const bytes = new TextEncoder().encode(text)
  if (bytes.length > 78) return ''
  const side = 33,
    grid = Array.from({ length: side }, () => Array(side).fill(null))
  function set(x, y, on) {
    if (x >= 0 && x < side && y >= 0 && y < side) grid[y][x] = Boolean(on)
  }
  for (let i = 0; i < side; i++) {
    set(6, i, i % 2 === 0)
    set(i, 6, i % 2 === 0)
  }
  for (const [x, y] of [
    [3, 3],
    [29, 3],
    [3, 29],
    [26, 26],
  ]) {
    const align = x === 26
    for (let j = -4; j <= 4; j++)
      for (let i = -4; i <= 4; i++) {
        const r = Math.max(Math.abs(i), Math.abs(j))
        if (align && r > 2) continue
        set(x + i, y + j, align ? r !== 1 : r !== 2 && r !== 4)
      }
  }
  const b = (i) => (0x77c4 >> i) & 1
  for (let i = 0; i < 6; i++) set(8, i, b(i))
  set(8, 7, b(6))
  set(8, 8, b(7))
  set(7, 8, b(8))
  for (let i = 9; i < 15; i++) set(14 - i, 8, b(i))
  for (let i = 0; i < 8; i++) set(side - 1 - i, 8, b(i))
  for (let i = 8; i < 15; i++) set(8, side - 15 + i, b(i))
  set(8, side - 8, true)
  const all = words(bytes)
  let idx = 0
  for (let x = side - 1; x > 0; x -= 2) {
    if (x === 6) x--
    for (let k = 0; k < side; k++) {
      const y = ((x + 1) & 2) === 0 ? side - 1 - k : k
      for (const xx of [x, x - 1]) {
        if (grid[y][xx] !== null) continue
        const bit = (all[idx >> 3] >> (7 - (idx % 8))) & 1
        set(xx, y, bit ^ ((xx + y) % 2 === 0 ? 1 : 0))
        idx++
      }
    }
  }
  let path = ''
  grid.forEach((row, y) =>
    row.forEach((v, x) => {
      if (v) path += `M${x} ${y}h1v1h-1Z`
    }),
  )
  return `<svg viewBox="-4 -4 41 41" role="img" aria-label="本机入组链接二维码" shape-rendering="crispEdges"><rect width="41" height="41" x="-4" y="-4" fill="#fff"/><path d="${path}"/></svg>`
}
