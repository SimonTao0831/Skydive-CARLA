export class Keys {
  held = new Map()
  state() { return [...this.held.keys()].sort().join("") }
  clear() { this.held.clear() }
  expire(now) {
    if ([...this.held.values()].some(start => now - start >= 5000)) {
      this.clear()
      return true
    }
    return false
  }
  event(code, down, repeat, now) {
    if (code !== "Space" && !/^Key[WASDXR]$/.test(code)) return "ignored"
    const k = code === "Space" ? code : code.slice(-1)
    if (down) {
      if (repeat || this.held.has(k)) return this.held.has(k) ? "repeat" : "orphan"
      this.held.set(k, now)
      return "press"
    }
    return this.held.delete(k) ? "release" : "orphan"
  }
}
